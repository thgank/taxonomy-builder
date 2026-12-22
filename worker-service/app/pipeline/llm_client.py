from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.config import config
from app.logger import get_logger

log = get_logger(__name__)

ALLOWED_DECISIONS = {"accept", "reject", "reverse", "unsure"}
ALLOWED_RELATIONS = {"is_a", "part_of", "related", "not_taxonomic", "unknown"}
ALLOWED_REJECTION_CATEGORIES = {
    "not_subtype",
    "part_of",
    "attribute",
    "paper_artifact",
    "evaluation_artifact",
    "generic_label",
    "unknown",
}


@dataclass(frozen=True)
class LlmEdgeJudgment:
    decision: str
    confidence: float
    relation: str
    correct_parent: str | None
    correct_child: str | None
    reason: str
    raw: dict
    rejection_category: str = "unknown"


def _clamp_confidence(value: Any) -> float:
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        numeric = 0.0
    return max(0.0, min(1.0, numeric))


def parse_llm_edge_judgment(payload: dict | str) -> LlmEdgeJudgment | None:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return None
    if not isinstance(payload, dict):
        return None

    decision = str(payload.get("decision") or "unsure").strip().lower()
    if decision not in ALLOWED_DECISIONS:
        decision = "unsure"

    relation = str(payload.get("relation") or "unknown").strip().lower()
    if relation not in ALLOWED_RELATIONS:
        relation = "unknown"

    rejection_category = str(payload.get("rejection_category") or "unknown").strip().lower()
    if rejection_category not in ALLOWED_REJECTION_CATEGORIES:
        rejection_category = "unknown"

    reason = str(payload.get("reason") or "").strip()
    if len(reason) > 500:
        reason = reason[:500]

    correct_parent = payload.get("correct_parent")
    correct_child = payload.get("correct_child")
    return LlmEdgeJudgment(
        decision=decision,
        confidence=_clamp_confidence(payload.get("confidence")),
        relation=relation,
        correct_parent=str(correct_parent).strip() if correct_parent else None,
        correct_child=str(correct_child).strip() if correct_child else None,
        reason=reason,
        raw=dict(payload),
        rejection_category=rejection_category,
    )


def _extract_message_content(response_payload: dict) -> str | None:
    choices = response_payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    message = first.get("message")
    if not isinstance(message, dict):
        return None
    content = message.get("content")
    return str(content).strip() if content is not None else None


def _chat_completion_body(payload: dict) -> dict:
    return {
        "model": payload.get("model") or config.llm_model,
        "messages": payload.get("messages") or [],
        "temperature": float(payload.get("temperature", config.llm_temperature)),
        "top_p": float(payload.get("top_p", config.llm_top_p)),
        "max_tokens": int(payload.get("max_tokens", config.llm_max_tokens)),
        "response_format": {"type": "json_object"},
    }


def judge_edge(payload: dict, http_client: Any | None = None) -> LlmEdgeJudgment | None:
    if not bool(payload.get("enabled", config.llm_edge_judge_enabled)):
        return None

    try:
        import httpx
    except ImportError:
        log.warning("httpx is not available, skipping LLM edge judgment")
        return None

    url = f"{config.llm_base_url.rstrip('/')}/chat/completions"
    headers = {
        "Authorization": f"Bearer {config.llm_api_key}",
        "Content-Type": "application/json",
    }
    body = _chat_completion_body(payload)
    last_error: Exception | None = None

    for attempt in range(2):
        try:
            if http_client is None:
                with httpx.Client(timeout=float(config.llm_timeout_seconds)) as client:
                    response = client.post(url, headers=headers, json=body)
            else:
                response = http_client.post(url, headers=headers, json=body, timeout=float(config.llm_timeout_seconds))
            response.raise_for_status()
            response_payload = response.json()
            content = _extract_message_content(response_payload)
            if not content:
                log.warning("LLM edge judgment skipped: empty chat completion content")
                return None
            judgment = parse_llm_edge_judgment(content)
            if judgment is None:
                log.warning("LLM edge judgment skipped: invalid JSON response")
            return judgment
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_error = exc
            if attempt == 0:
                continue
            break
        except httpx.HTTPStatusError as exc:
            last_error = exc
            status = getattr(exc.response, "status_code", 0) if exc.response is not None else 0
            if attempt == 0 and status >= 500:
                continue
            break
        except Exception as exc:
            last_error = exc
            break

    log.warning("LLM edge judgment unavailable, skipping LLM scoring: %s", last_error)
    return None
