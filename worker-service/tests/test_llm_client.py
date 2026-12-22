import json
from types import ModuleType

from app.pipeline import llm_client


class _FakeResponse:
    def __init__(self, content):
        self._content = content

    def raise_for_status(self):
        return None

    def json(self):
        return {"choices": [{"message": {"content": self._content}}]}


class _FakeHttpClient:
    def __init__(self, content=None, exc=None):
        self.content = content
        self.exc = exc
        self.calls = 0
        self.last_kwargs = None

    def post(self, *_args, **_kwargs):
        self.calls += 1
        self.last_kwargs = _kwargs
        if self.exc:
            raise self.exc("timeout")
        return _FakeResponse(self.content)


def _install_fake_httpx(monkeypatch):
    class FakeTimeoutException(Exception):
        pass

    class FakeTransportError(Exception):
        pass

    class FakeHTTPStatusError(Exception):
        def __init__(self, *args, response=None):
            super().__init__(*args)
            self.response = response

    httpx = ModuleType("httpx")
    httpx.TimeoutException = FakeTimeoutException
    httpx.TransportError = FakeTransportError
    httpx.HTTPStatusError = FakeHTTPStatusError
    monkeypatch.setitem(__import__("sys").modules, "httpx", httpx)
    return httpx


def test_parse_llm_edge_judgment_clamps_and_normalizes():
    payload = {
        "decision": "maybe",
        "confidence": 1.7,
        "relation": "taxonomy",
        "correct_parent": "energy",
        "correct_child": "battery",
        "rejection_category": "paper_artifact",
        "reason": "x" * 700,
    }

    judgment = llm_client.parse_llm_edge_judgment(payload)

    assert judgment is not None
    assert judgment.decision == "unsure"
    assert judgment.relation == "unknown"
    assert judgment.confidence == 1.0
    assert judgment.rejection_category == "paper_artifact"
    assert len(judgment.reason) == 500


def test_judge_edge_parses_openai_compatible_response(monkeypatch):
    _install_fake_httpx(monkeypatch)
    client = _FakeHttpClient(
        json.dumps(
            {
                "decision": "accept",
                "confidence": 0.82,
                "relation": "is_a",
                "correct_parent": None,
                "correct_child": None,
                "reason": "narrower concept",
            }
        )
    )

    judgment = llm_client.judge_edge({"enabled": True, "messages": []}, http_client=client)

    assert judgment is not None
    assert judgment.decision == "accept"
    assert judgment.confidence == 0.82
    assert client.calls == 1
    assert client.last_kwargs["json"]["response_format"] == {"type": "json_object"}


def test_judge_edge_handles_invalid_json_and_network_errors(monkeypatch):
    fake_httpx = _install_fake_httpx(monkeypatch)

    invalid = llm_client.judge_edge(
        {"enabled": True, "messages": []},
        http_client=_FakeHttpClient("not json"),
    )
    assert invalid is None

    failing_client = _FakeHttpClient(exc=fake_httpx.TimeoutException)
    failed = llm_client.judge_edge({"enabled": True, "messages": []}, http_client=failing_client)

    assert failed is None
    assert failing_client.calls == 2


def test_judge_edge_disabled_does_not_import_or_call_http(monkeypatch):
    monkeypatch.delitem(__import__("sys").modules, "httpx", raising=False)
    client = _FakeHttpClient("{}")

    assert llm_client.judge_edge({"enabled": False, "messages": []}, http_client=client) is None
    assert client.calls == 0
