from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.db import Concept, ConceptOccurrence
from app.pipeline import term_extraction
from app.pipeline.term_extraction_methods import Term

TEXTS = [
    ("d1", "Industrial robots, robotic arms. A robot arm: welding robots."),
    ("d1", "The robot arm of robots."),
    ("d2", "Mobile robots. Welding robots and the robot arm."),
    ("d3", "Mobile robots."),
]


@pytest.fixture
def job(monkeypatch):
    """Runs the stage on plain text, as if no spaCy model was installed."""
    state = SimpleNamespace(events=[], progress=[], added=[], cancelled=lambda: False)
    monkeypatch.setattr(term_extraction, "load_spacy", lambda lang: None)
    monkeypatch.setattr(term_extraction, "is_job_cancelled", lambda session, job_id: state.cancelled())
    monkeypatch.setattr(
        term_extraction, "add_job_event", lambda session, job_id, level, message: state.events.append((level, message))
    )
    monkeypatch.setattr(
        term_extraction, "update_job_status", lambda session, job_id, status, progress: state.progress.append(progress)
    )

    def run(texts, **params):
        chunks = [
            SimpleNamespace(id=f"c{i}", document_id=doc, chunk_index=i, text=text, lang="en") for i, (doc, text) in enumerate(texts)
        ]
        for log in (state.events, state.progress, state.added):
            log.clear()
        state.chunks = {chunk.id: chunk for chunk in chunks}
        session = MagicMock()
        query = session.query.return_value
        query.join.return_value.filter.return_value.order_by.return_value.all.return_value = chunks
        session.add.side_effect = state.added.append
        session.add_all.side_effect = state.added.extend
        term_extraction.handle_terms(session, {"jobId": "job", "collectionId": "col", "params": params})
        state.session = session
        state.concepts = {row.canonical: row for row in state.added if isinstance(row, Concept)}
        state.occurrences = [row for row in state.added if isinstance(row, ConceptOccurrence)]
        return state

    return run


def test_terms_and_their_mentions_are_stored(job):
    result = job(TEXTS, min_freq=2, min_doc_freq=2, min_term_quality_score=0)

    assert {"robot arm", "mobile robots", "welding robots"} <= {label.lower() for label in result.concepts}
    robot = next(row for label, row in result.concepts.items() if label.lower() in ("robot", "robots"))
    assert {"robots", "robot"} <= {form.lower() for form in robot.surface_forms}
    assert robot.lang == "en" and 0 < robot.score <= 1
    # Every stored offset points at one of the spellings.
    forms = {row.id: {form.lower() for form in row.surface_forms} for row in result.concepts.values()}
    for row in result.occurrences:
        text = result.chunks[row.chunk_id].text
        assert text[row.start_offset : row.end_offset].lower() in forms[row.concept_id]
        assert text[row.start_offset : row.end_offset] in row.snippet
    assert result.session.commit.called
    assert result.events[0] == ("INFO", "Term extraction started")
    assert result.events[-1] == ("INFO", f"Term extraction complete: {len(result.concepts)} concepts stored")
    assert any(level == "WARN" and "No spaCy model for 'en'" in message for level, message in result.events)
    assert result.progress[-1] == 100


def test_quality_threshold_and_limit_are_respected(job):
    assert len(job(TEXTS, max_terms=2, min_term_quality_score=0).concepts) == 2
    assert not job(TEXTS, min_term_quality_score=1.1).occurrences


def test_collection_without_chunks(job):
    result = job([])

    assert ("WARN", "No chunks found for term extraction") in result.events
    assert result.progress[-1] == 100
    assert not result.added


def test_cancelled_job_stores_nothing(job, monkeypatch):
    calls = iter([True])
    monkeypatch.setattr(term_extraction, "is_job_cancelled", lambda session, job_id: next(calls))
    assert not job(TEXTS).added
    # Large collections are also checked while they are parsed.
    calls = iter([True])
    monkeypatch.setattr(term_extraction, "is_job_cancelled", lambda session, job_id: next(calls))
    assert not job([("d", "A robot.")] * 500).added


def test_chunks_are_grouped_by_language_in_the_order_of_file_names():
    session = MagicMock()
    chunks = [SimpleNamespace(lang="en"), SimpleNamespace(lang="ru-RU"), SimpleNamespace(lang=None)]
    order_by = session.query.return_value.join.return_value.filter.return_value.order_by
    order_by.return_value.all.return_value = chunks

    assert term_extraction.load_chunks_by_lang(session, "col") == {"en": [chunks[0], chunks[2]], "ru": [chunks[1]]}
    assert str(order_by.call_args.args[0]) == "Document.filename"  # ids are random, names are not


def test_terms_with_the_same_label_become_one_concept():
    first, second = Term(("data",)), Term(("datum",))
    first.forms["data", 2] = 5
    first.mentions = [(0, 0, 4)]
    second.forms["Data", 2] = 3
    second.mentions = [(1, 0, 4)]

    concepts = term_extraction._by_label({("data",): 0.9, ("datum",): 0.5}, {("data",): first, ("datum",): second})

    ((label, (term, score)),) = concepts.items()
    assert (label, score, term.mentions) == ("data", 0.9, [(0, 0, 4), (1, 0, 4)])
