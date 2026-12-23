import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.db import Concept, TaxonomyEdge
from app.pipeline.taxonomy_build import build_persistence


def _ctx():
    session = MagicMock()
    session.added = []
    session.add.side_effect = session.added.append
    session.add_all.side_effect = lambda rows: session.added.extend(rows)
    return SimpleNamespace(
        session=session,
        job_id="job-1",
        collection_id=uuid.uuid4(),
        taxonomy_version_id=uuid.uuid4(),
        dominant_lang="ru",
        settings=SimpleNamespace(method="hybrid"),
        concept_map={"кошка": SimpleNamespace(id=uuid.uuid4()), "собака": SimpleNamespace(id=uuid.uuid4())},
    )


def _pair(parent, child, evidence):
    return {"hypernym": parent, "hyponym": child, "score": 0.9, "evidence": evidence}


def test_edges_are_replaced_and_new_classes_become_concepts():
    ctx = _ctx()
    known = dict(ctx.concept_map)

    count = build_persistence.persist_taxonomy_edges(
        ctx, [_pair("животное", "кошка", {"method": "lexicon"}), _pair("животное", "собака", [{"method": "hearst"}])]
    )

    assert count == 2
    ctx.session.query.assert_called_once_with(TaxonomyEdge)
    ctx.session.query.return_value.filter.return_value.delete.assert_called_once()
    (animal,) = [row for row in ctx.session.added if isinstance(row, Concept)]
    assert (animal.canonical, animal.surface_forms, animal.lang, animal.score) == ("животное", ["животное"], "ru", 0.0)
    assert animal.collection_id == ctx.collection_id
    edges = [row for row in ctx.session.added if isinstance(row, TaxonomyEdge)]
    assert [(e.parent_concept_id, e.child_concept_id) for e in edges] == [(animal.id, known[c].id) for c in ("кошка", "собака")]
    assert [e.evidence for e in edges] == [[{"method": "lexicon"}], [{"method": "hearst"}]]
    assert ctx.concept_map["животное"] is animal
    ctx.session.commit.assert_called_once()


def test_finalize_helpers_emit_status_updates(monkeypatch):
    ctx = _ctx()
    events, statuses = [], []
    monkeypatch.setattr(build_persistence, "add_job_event", lambda _session, _job_id, level, message: events.append((level, message)))
    monkeypatch.setattr(build_persistence, "update_job_status", lambda _session, _job_id, status, progress=0: statuses.append((status, progress)))
    monkeypatch.setattr(build_persistence, "update_taxonomy_status", lambda _session, _id, status: statuses.append(status))

    build_persistence.finalize_success(ctx, 3)
    build_persistence.finalize_success(ctx, 4, mark_taxonomy_ready=False)
    build_persistence.finalize_empty(ctx, "nothing to build")
    build_persistence.finalize_empty(ctx, "still building", mark_taxonomy_ready=False)

    assert events == [
        ("INFO", "Taxonomy build complete: 3 edges, method=hybrid"),
        ("INFO", "Taxonomy build complete: 4 edges, method=hybrid"),
        ("WARN", "nothing to build"),
        ("WARN", "still building"),
    ]
    assert statuses == ["READY", ("RUNNING", 100), ("RUNNING", 100), "READY", ("RUNNING", 100), ("RUNNING", 100)]
