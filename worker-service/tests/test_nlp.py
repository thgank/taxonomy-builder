from types import SimpleNamespace
from unittest.mock import MagicMock
import uuid

import pytest

from app.pipeline import nlp


def _query_all(result):
    query = MagicMock()
    query.filter.return_value = query
    query.order_by.return_value = query
    query.all.return_value = result
    return query


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("Plain English text", "en"),
        ("Эта система обрабатывает данные", "ru"),
        ("Бұл жүйе деректерді өңдейді", "kk"),
        # A Kazakh name does not make a Russian sentence Kazakh.
        ("Столица Казахстана несколько раз меняла название, сегодня это снова Астана (каз. Астана қаласы)", "ru"),
        ("Модель BERT обучена на текстах Википедии", "ru"),
        ("The Russian word спутник means satellite", "en"),
    ],
)
def test_alphabet_tells_the_language(text, lang):
    assert nlp.detect_language(text) == lang


@pytest.mark.parametrize("text", ["", None, "12 + 30", "..."])
def test_text_without_letters_gets_the_default_language(text):
    assert nlp.detect_language(text) == nlp.config.default_language


def test_unsupported_language_falls_back_to_the_default(monkeypatch):
    monkeypatch.setattr(nlp, "config", SimpleNamespace(supported_languages=("en",), default_language="en"))
    assert nlp.detect_language("Эта система обрабатывает данные") == "en"


def test_handle_nlp_updates_chunk_languages_and_progress(monkeypatch):
    doc = SimpleNamespace(id=uuid.uuid4())
    chunks = [
        SimpleNamespace(document_id=doc.id, chunk_index=0, text="Battery storage helps resilience", lang=None),
        SimpleNamespace(document_id=doc.id, chunk_index=1, text="Эта система устойчива", lang="ru"),
    ]
    session = MagicMock()
    session.query.side_effect = [_query_all([doc]), _query_all(chunks)]
    statuses = []
    events = []
    monkeypatch.setattr(nlp, "detect_language", lambda text: "en" if "Battery" in text else "ru")
    monkeypatch.setattr(nlp, "is_job_cancelled", lambda _session, _job_id: False)
    monkeypatch.setattr(nlp, "update_job_status", lambda _session, _job_id, status, progress=0: statuses.append((status, progress)))
    monkeypatch.setattr(nlp, "add_job_event", lambda _session, _job_id, level, message: events.append((level, message)))

    nlp.handle_nlp(session, {"jobId": "job-1", "collectionId": "col-1"})

    assert chunks[0].lang == "en"
    assert chunks[1].lang == "ru"
    assert statuses[0] == ("RUNNING", 0)
    assert statuses[-1] == ("RUNNING", 100)
    assert any("NLP finished: 2 chunks" in message for _level, message in events)
    assert session.commit.call_count >= 1


def test_handle_nlp_warns_when_collection_has_no_chunks(monkeypatch):
    doc = SimpleNamespace(id=uuid.uuid4())
    session = MagicMock()
    session.query.side_effect = [_query_all([doc]), _query_all([])]
    statuses = []
    events = []
    monkeypatch.setattr(nlp, "update_job_status", lambda _session, _job_id, status, progress=0: statuses.append((status, progress)))
    monkeypatch.setattr(nlp, "add_job_event", lambda _session, _job_id, level, message: events.append((level, message)))

    nlp.handle_nlp(session, {"jobId": "job-1", "collectionId": "col-1"})

    assert ("WARN", "No chunks to process") in events
    assert statuses[-1] == ("RUNNING", 100)


def test_handle_nlp_cancels_midway_and_commits_progress(monkeypatch):
    doc = SimpleNamespace(id="doc-1")
    chunks = [
        SimpleNamespace(document_id=doc.id, chunk_index=i, text=f"chunk {i}", lang=None)
        for i in range(101)
    ]
    session = MagicMock()
    session.query.side_effect = [_query_all([doc]), _query_all(chunks)]
    statuses = []
    events = []

    monkeypatch.setattr(nlp, "detect_language", lambda _text: "en")
    monkeypatch.setattr(nlp, "update_job_status", lambda _session, _job_id, status, progress=0: statuses.append((status, progress)))
    monkeypatch.setattr(nlp, "add_job_event", lambda _session, _job_id, level, message: events.append((level, message)))
    monkeypatch.setattr(nlp, "is_job_cancelled", lambda _session, _job_id: True)

    nlp.handle_nlp(session, {"jobId": "job-1", "collectionId": "col-1"})

    assert statuses[0] == ("RUNNING", 0)
    assert len(statuses) == 1
    assert events[0] == ("INFO", "NLP preprocessing started")


def test_handle_nlp_commits_every_hundred_chunks(monkeypatch):
    doc = SimpleNamespace(id="doc-2")
    chunks = [
        SimpleNamespace(document_id=doc.id, chunk_index=i, text=f"Battery chunk {i}", lang=None)
        for i in range(100)
    ]
    session = MagicMock()
    session.query.side_effect = [_query_all([doc]), _query_all(chunks)]
    statuses = []

    monkeypatch.setattr(nlp, "detect_language", lambda _text: "en")
    monkeypatch.setattr(nlp, "add_job_event", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(nlp, "is_job_cancelled", lambda _session, _job_id: False)
    monkeypatch.setattr(nlp, "update_job_status", lambda _session, _job_id, status, progress=0: statuses.append((status, progress)))

    nlp.handle_nlp(session, {"jobId": "job-2", "collectionId": "col-2"})

    assert ("RUNNING", 100) in statuses
    assert session.commit.call_count >= 2
