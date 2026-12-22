import json
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock

from app import consumer


def test_consumer_helpers_cover_fallback_logging_lock_release_and_start(monkeypatch):
    assert consumer._resolve_job_type(MagicMock(), {}, None) is None

    query = MagicMock()
    query.filter.return_value = query
    query.first.return_value = None
    session = MagicMock()
    session.query.return_value = query
    assert consumer._resolve_job_type(session, {}, "job-1") is None

    good_session = MagicMock()
    consumer._log_to_dlq(good_session, "job-1", "queue", "routing", {"x": 1}, "boom", 2)
    good_session.add.assert_called_once()
    good_session.commit.assert_called_once()

    bad_session = MagicMock()
    bad_session.add.side_effect = RuntimeError("db down")
    consumer._log_to_dlq(bad_session, "job-1", "queue", "routing", {"x": 1}, "boom", 2)

    collection = SimpleNamespace(active_job_id="job-1")
    job = SimpleNamespace(collection_id="col-1")
    job_query = MagicMock()
    job_query.filter.return_value = job_query
    job_query.first.return_value = job
    collection_query = MagicMock()
    collection_query.filter.return_value = collection_query
    collection_query.first.return_value = collection
    release_session = MagicMock()
    release_session.query.side_effect = [job_query, collection_query]
    consumer._release_collection_lock(release_session, "job-1")
    assert collection.active_job_id is None
    release_session.commit.assert_called_once()

    release_session_fail = MagicMock()
    release_session_fail.query.side_effect = RuntimeError("query failed")
    consumer._release_collection_lock(release_session_fail, "job-2")

    params_seen = {}
    callbacks = []

    class FakeParams:
        def __init__(self, url):
            self.url = url
            self.heartbeat = None
            self.blocked_connection_timeout = None

    monkeypatch.setattr(consumer.pika, "URLParameters", FakeParams)

    def _consume(queue, on_message_callback):
        callbacks.append((queue, on_message_callback))

    fake_channel = MagicMock()
    fake_channel.basic_consume.side_effect = _consume
    fake_channel.start_consuming.side_effect = KeyboardInterrupt()

    def _blocking_connection(params):
        params_seen["params"] = params
        return SimpleNamespace(
            channel=lambda: fake_channel,
            close=lambda: params_seen.setdefault("closed", True),
        )

    monkeypatch.setattr(
        consumer.pika,
        "BlockingConnection",
        _blocking_connection,
    )

    consumer.start_consumer({"taxonomy.import": lambda session, msg: None})

    assert params_seen["params"].heartbeat == 600
    assert params_seen["params"].blocked_connection_timeout == 300
    fake_channel.basic_qos.assert_called_once_with(prefetch_count=1)
    assert callbacks
    fake_channel.stop_consuming.assert_called_once()


def test_consumer_on_message_handles_parse_fail_and_finalize_failures(monkeypatch):
    channel = MagicMock()
    method = SimpleNamespace(delivery_tag=7, routing_key="evaluate", exchange="taxonomy")
    properties = SimpleNamespace(headers={})

    consumer._on_message(lambda session, msg: None, channel, method, properties, b"not-json")
    channel.basic_nack.assert_called_once_with(delivery_tag=7, requeue=False)

    session = MagicMock()
    monkeypatch.setattr(consumer, "get_session", lambda: session)
    monkeypatch.setattr(consumer, "is_job_cancelled", lambda *_args: False)
    monkeypatch.setattr(consumer, "_release_collection_lock", lambda *_args: (_ for _ in ()).throw(RuntimeError("release failed")))
    monkeypatch.setattr(consumer, "update_job_status", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(consumer, "add_job_event", lambda *_args, **_kwargs: None)

    channel.reset_mock()
    consumer._on_message(
        lambda session, msg: None,
        channel,
        method,
        properties,
        json.dumps({"jobId": "job-8", "jobType": "FULL_PIPELINE"}).encode(),
    )
    channel.basic_ack.assert_called_once_with(delivery_tag=7)

    retry_session = MagicMock()
    monkeypatch.setattr(consumer, "get_session", lambda: retry_session)
    monkeypatch.setattr(consumer, "add_job_event", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("event failed")))
    monkeypatch.setattr(consumer, "update_job_status", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("status failed")))
    channel.reset_mock()
    consumer._on_message(
        lambda session, msg: (_ for _ in ()).throw(RuntimeError("fatal")),
        channel,
        SimpleNamespace(delivery_tag=8, routing_key="terms", exchange="taxonomy"),
        SimpleNamespace(headers={}),
        json.dumps({"jobId": "job-9", "jobType": "FULL_PIPELINE"}).encode(),
    )
    channel.basic_publish.assert_called_once()
    channel.basic_ack.assert_called_once_with(delivery_tag=8)

    failing_session = MagicMock()
    monkeypatch.setattr(consumer, "get_session", lambda: failing_session)
    monkeypatch.setattr(consumer, "_log_to_dlq", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(consumer, "update_job_status", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("status fail")))
    monkeypatch.setattr(consumer, "_release_collection_lock", lambda *_args, **_kwargs: None)
    channel.reset_mock()
    consumer._on_message(
        lambda session, msg: (_ for _ in ()).throw(RuntimeError("fatal")),
        channel,
        SimpleNamespace(delivery_tag=9, routing_key="terms", exchange="taxonomy"),
        SimpleNamespace(headers={"x-retry-count": consumer.MAX_RETRIES}),
        json.dumps({"jobId": "job-10", "jobType": "FULL_PIPELINE"}).encode(),
    )
    channel.basic_nack.assert_called_once_with(delivery_tag=9, requeue=False)
