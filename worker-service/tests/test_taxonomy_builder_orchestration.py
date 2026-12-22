from types import SimpleNamespace
from unittest.mock import MagicMock

from app.pipeline import taxonomy_builder


def _ctx(global_selector_enabled=True, enforce_quality_gate=False, enable_stage_c_global_optimizer=False):
    return SimpleNamespace(
        concepts=["concept-1"],
        session=MagicMock(),
        job_id="job-1",
        taxonomy_version_id="tax-1",
        threshold_profile_id=None,
        settings=SimpleNamespace(
            global_selector_enabled=global_selector_enabled,
            enable_stage_c_global_optimizer=enable_stage_c_global_optimizer,
            enforce_quality_gate=enforce_quality_gate,
            max_depth=6,
        ),
    )


def _edge(parent, child, score=0.8):
    return {"hypernym": parent, "hyponym": child, "score": score, "evidence": []}


def test_handle_build_finalizes_empty_when_no_concepts(monkeypatch):
    ctx = _ctx()
    finalize_calls = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: SimpleNamespace(concepts=[]))
    monkeypatch.setattr(
        taxonomy_builder,
        "finalize_empty",
        lambda context, message, **kwargs: finalize_calls.append((message, kwargs.get("mark_taxonomy_ready"))),
    )
    monkeypatch.setattr(taxonomy_builder, "update_job_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "update_taxonomy_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "add_job_event", lambda *args, **kwargs: None)

    taxonomy_builder.handle_build(MagicMock(), {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"})

    assert finalize_calls == [("No concepts found — skipping build", True)]


def test_handle_build_finalizes_empty_when_no_pairs(monkeypatch):
    ctx = _ctx()
    state = SimpleNamespace(candidate_logs=[], ranker_enabled=False, unique_pairs=[], selector_stats=None)
    finalize_calls = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: ctx)
    monkeypatch.setattr(taxonomy_builder, "build_all_relation_candidates", lambda context: [])
    monkeypatch.setattr(taxonomy_builder, "build_initial_state", lambda context, all_pairs: state)
    monkeypatch.setattr(taxonomy_builder, "apply_connectivity_expansion", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "run_postprocess_and_recovery", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "apply_synthetic_parent_induction", lambda *args, **kwargs: {"enabled": False, "added_edges": 0})
    monkeypatch.setattr(taxonomy_builder, "persist_edge_candidates", lambda context, logs: len(logs))
    monkeypatch.setattr(taxonomy_builder, "is_job_cancelled", lambda *args, **kwargs: False)
    monkeypatch.setattr(
        taxonomy_builder,
        "finalize_empty",
        lambda context, message, **kwargs: finalize_calls.append((message, kwargs.get("mark_taxonomy_ready"))),
    )
    monkeypatch.setattr(taxonomy_builder, "update_job_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "update_taxonomy_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "add_job_event", lambda *args, **kwargs: None)

    taxonomy_builder.handle_build(MagicMock(), {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"})

    assert finalize_calls == [("No taxonomy relations found", True)]


def test_handle_build_uses_synthetic_fallback_before_empty_finalize(monkeypatch):
    ctx = _ctx(global_selector_enabled=False, enforce_quality_gate=False)
    state = SimpleNamespace(candidate_logs=[], ranker_enabled=False, unique_pairs=[], selector_stats=None)
    finalize_empty_calls = []
    persisted_pairs = []
    events = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: ctx)
    monkeypatch.setattr(taxonomy_builder, "build_all_relation_candidates", lambda context: [])
    monkeypatch.setattr(taxonomy_builder, "build_initial_state", lambda context, all_pairs: state)
    monkeypatch.setattr(taxonomy_builder, "apply_connectivity_expansion", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "run_postprocess_and_recovery", lambda *args, **kwargs: None)

    def synthetic(_ctx, current_state):
        current_state.unique_pairs.append({"hypernym": "knowledge domain", "hyponym": "space exploration"})
        current_state.candidate_logs.append({"method": "synthetic_parent_induction"})
        return {"enabled": True, "added_edges": 1, "created_parents": 1, "clusters": 1}

    monkeypatch.setattr(taxonomy_builder, "apply_synthetic_parent_induction", synthetic)
    monkeypatch.setattr(taxonomy_builder, "persist_edge_candidates", lambda context, logs: len(logs))
    monkeypatch.setattr(taxonomy_builder, "check_quality_gate", lambda *args, **kwargs: [])
    monkeypatch.setattr(taxonomy_builder, "persist_taxonomy_edges", lambda context, pairs: persisted_pairs.extend(pairs) or len(pairs))
    monkeypatch.setattr(taxonomy_builder, "finalize_success", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "finalize_empty", lambda *args, **kwargs: finalize_empty_calls.append(args))
    monkeypatch.setattr(taxonomy_builder, "update_job_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "update_taxonomy_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "add_job_event", lambda session, job_id, level, message: events.append((level, message)))
    monkeypatch.setattr(taxonomy_builder, "is_job_cancelled", lambda *args, **kwargs: False)

    taxonomy_builder.handle_build(MagicMock(), {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"})

    assert finalize_empty_calls == []
    assert persisted_pairs == [{"hypernym": "knowledge domain", "hyponym": "space exploration"}]
    assert any("Synthetic parent induction:" in message for _level, message in events)


def test_handle_build_marks_failed_when_quality_gate_is_enforced(monkeypatch):
    ctx = _ctx(global_selector_enabled=False, enforce_quality_gate=True)
    state = SimpleNamespace(candidate_logs=[], ranker_enabled=False, unique_pairs=[_edge("a", "b")])
    statuses = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: ctx)
    monkeypatch.setattr(taxonomy_builder, "build_all_relation_candidates", lambda context: [_edge("a", "b")])
    monkeypatch.setattr(taxonomy_builder, "build_initial_state", lambda context, all_pairs: state)
    monkeypatch.setattr(taxonomy_builder, "apply_connectivity_expansion", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "run_postprocess_and_recovery", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "persist_edge_candidates", lambda *args, **kwargs: 0)
    monkeypatch.setattr(taxonomy_builder, "check_quality_gate", lambda *args, **kwargs: ["low coverage"])
    monkeypatch.setattr(taxonomy_builder, "update_job_status", lambda session, job_id, status, **kwargs: statuses.append((status, kwargs)))
    monkeypatch.setattr(taxonomy_builder, "update_taxonomy_status", lambda session, tax_id, status: statuses.append((status, {})))
    monkeypatch.setattr(taxonomy_builder, "add_job_event", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "is_job_cancelled", lambda *args, **kwargs: False)

    taxonomy_builder.handle_build(MagicMock(), {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"})

    assert ("FAILED", {}) in statuses
    assert any(status == "FAILED" and kwargs.get("error_message") == "Quality gate failed: low coverage" for status, kwargs in statuses)


def test_job_cancelled_while_edges_are_judged_stores_nothing(monkeypatch):
    ctx = _ctx(global_selector_enabled=False)
    state = SimpleNamespace(candidate_logs=[], ranker_enabled=False, unique_pairs=[_edge("a", "b")])
    answers = iter([False, True])  # before the edges are judged and after it
    stored = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: ctx)
    monkeypatch.setattr(taxonomy_builder, "build_all_relation_candidates", lambda context: [_edge("a", "b")])
    monkeypatch.setattr(taxonomy_builder, "build_initial_state", lambda context, all_pairs: state)
    monkeypatch.setattr(taxonomy_builder, "is_job_cancelled", lambda *args, **kwargs: next(answers))
    for name in ("persist_taxonomy_edges", "finalize_success"):
        monkeypatch.setattr(taxonomy_builder, name, lambda *args, **kwargs: stored.append(args))
    for name in ("apply_connectivity_expansion", "run_postprocess_and_recovery", "update_job_status", "update_taxonomy_status", "add_job_event"):
        monkeypatch.setattr(taxonomy_builder, name, lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "persist_edge_candidates", lambda *args, **kwargs: 0)

    taxonomy_builder.handle_build(MagicMock(), {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"})

    assert stored == []


def test_handle_build_successfully_persists_edges_and_finalizes(monkeypatch):
    ctx = _ctx(global_selector_enabled=True, enforce_quality_gate=False)
    state = SimpleNamespace(candidate_logs=["candidate"], ranker_enabled=True, unique_pairs=[_edge("parent", "child")], selector_stats=None)
    events = []
    finalize_success_calls = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: ctx)
    monkeypatch.setattr(taxonomy_builder, "build_all_relation_candidates", lambda context: [_edge("parent", "child")])
    monkeypatch.setattr(taxonomy_builder, "build_initial_state", lambda context, all_pairs: state)
    monkeypatch.setattr(taxonomy_builder, "apply_connectivity_expansion", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "run_postprocess_and_recovery", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "apply_synthetic_parent_induction", lambda *args, **kwargs: {"enabled": False, "added_edges": 0})
    monkeypatch.setattr(taxonomy_builder, "apply_global_edge_selector", lambda context, current_state: {"pool_size": 4, "selected": 1, "final_lcr": 0.91, "fallback": False})
    monkeypatch.setattr(taxonomy_builder, "persist_edge_candidates", lambda context, logs: len(logs))
    monkeypatch.setattr(taxonomy_builder, "check_quality_gate", lambda *args, **kwargs: [])
    monkeypatch.setattr(taxonomy_builder, "persist_taxonomy_edges", lambda context, pairs: len(pairs))
    monkeypatch.setattr(
        taxonomy_builder,
        "finalize_success",
        lambda context, stored, **kwargs: finalize_success_calls.append((stored, kwargs.get("mark_taxonomy_ready"))),
    )
    monkeypatch.setattr(taxonomy_builder, "update_job_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "update_taxonomy_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "add_job_event", lambda session, job_id, level, message: events.append((level, message)))
    monkeypatch.setattr(taxonomy_builder, "is_job_cancelled", lambda *args, **kwargs: False)

    taxonomy_builder.handle_build(MagicMock(), {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"})

    assert state.selector_stats["selected"] == 1
    assert finalize_success_calls == [(1, True)]
    assert any("Global selector:" in message for _level, message in events)


def test_handle_build_prefers_stage_c_optimizer_when_enabled(monkeypatch):
    ctx = _ctx(
        global_selector_enabled=True,
        enable_stage_c_global_optimizer=True,
        enforce_quality_gate=False,
    )
    state = SimpleNamespace(candidate_logs=["candidate"], ranker_enabled=True, unique_pairs=[_edge("parent", "child")], selector_stats=None)
    events = []
    stage_c_calls = []
    global_selector_calls = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: ctx)
    monkeypatch.setattr(taxonomy_builder, "build_all_relation_candidates", lambda context: [_edge("parent", "child")])
    monkeypatch.setattr(taxonomy_builder, "build_initial_state", lambda context, all_pairs: state)
    monkeypatch.setattr(taxonomy_builder, "apply_connectivity_expansion", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "run_postprocess_and_recovery", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "apply_synthetic_parent_induction", lambda *args, **kwargs: {"enabled": False, "added_edges": 0})
    monkeypatch.setattr(
        taxonomy_builder,
        "apply_stage_c_global_optimizer",
        lambda context, current_state: stage_c_calls.append((context, current_state))
        or {"pool_size": 5, "selected": 2, "final_lcr": 0.5, "final_coverage": 0.4, "fallback": False},
    )
    monkeypatch.setattr(
        taxonomy_builder,
        "apply_global_edge_selector",
        lambda *args, **kwargs: global_selector_calls.append(args) or {},
    )
    monkeypatch.setattr(taxonomy_builder, "persist_edge_candidates", lambda context, logs: len(logs))
    monkeypatch.setattr(taxonomy_builder, "check_quality_gate", lambda *args, **kwargs: [])
    monkeypatch.setattr(taxonomy_builder, "persist_taxonomy_edges", lambda context, pairs: len(pairs))
    monkeypatch.setattr(taxonomy_builder, "finalize_success", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "update_job_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "update_taxonomy_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "add_job_event", lambda session, job_id, level, message: events.append((level, message)))
    monkeypatch.setattr(taxonomy_builder, "is_job_cancelled", lambda *args, **kwargs: False)

    taxonomy_builder.handle_build(MagicMock(), {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"})

    assert len(stage_c_calls) == 1
    assert global_selector_calls == []
    assert any("Stage C global optimizer:" in message for _level, message in events)
    assert any("After post-processing: 1 edges" == message for _level, message in events)


def test_handle_build_applies_synthetic_parent_induction_before_persisting(monkeypatch):
    ctx = _ctx(global_selector_enabled=False, enforce_quality_gate=False)
    state = SimpleNamespace(candidate_logs=[], ranker_enabled=False, unique_pairs=[_edge("parent", "child")], selector_stats=None)
    events = []
    persisted_pairs = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: ctx)
    monkeypatch.setattr(taxonomy_builder, "build_all_relation_candidates", lambda context: [_edge("parent", "child")])
    monkeypatch.setattr(taxonomy_builder, "build_initial_state", lambda context, all_pairs: state)
    monkeypatch.setattr(taxonomy_builder, "apply_connectivity_expansion", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "run_postprocess_and_recovery", lambda *args, **kwargs: None)

    def synthetic(_ctx, current_state):
        current_state.unique_pairs.append(_edge("synthetic parent", "orphan child"))
        return {"enabled": True, "added_edges": 1, "created_parents": 1, "clusters": 1}

    monkeypatch.setattr(taxonomy_builder, "apply_synthetic_parent_induction", synthetic)
    monkeypatch.setattr(taxonomy_builder, "persist_edge_candidates", lambda context, logs: len(logs))
    monkeypatch.setattr(taxonomy_builder, "check_quality_gate", lambda *args, **kwargs: [])
    monkeypatch.setattr(taxonomy_builder, "persist_taxonomy_edges", lambda context, pairs: persisted_pairs.extend(pairs) or len(pairs))
    monkeypatch.setattr(taxonomy_builder, "finalize_success", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "update_job_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "update_taxonomy_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "add_job_event", lambda session, job_id, level, message: events.append((level, message)))
    monkeypatch.setattr(taxonomy_builder, "is_job_cancelled", lambda *args, **kwargs: False)

    taxonomy_builder.handle_build(MagicMock(), {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"})

    assert _edge("synthetic parent", "orphan child") in persisted_pairs
    assert any("Synthetic parent induction:" in message for _level, message in events)


def test_handle_build_full_pipeline_defers_ready_until_evaluation(monkeypatch):
    ctx = _ctx(global_selector_enabled=False, enforce_quality_gate=False)
    state = SimpleNamespace(candidate_logs=[], ranker_enabled=False, unique_pairs=[_edge("parent", "child")], selector_stats=None)
    finalize_success_calls = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: ctx)
    monkeypatch.setattr(taxonomy_builder, "build_all_relation_candidates", lambda context: [_edge("parent", "child")])
    monkeypatch.setattr(taxonomy_builder, "build_initial_state", lambda context, all_pairs: state)
    monkeypatch.setattr(taxonomy_builder, "apply_connectivity_expansion", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "run_postprocess_and_recovery", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "apply_synthetic_parent_induction", lambda *args, **kwargs: {"enabled": False, "added_edges": 0})
    monkeypatch.setattr(taxonomy_builder, "persist_edge_candidates", lambda *args, **kwargs: 0)
    monkeypatch.setattr(taxonomy_builder, "check_quality_gate", lambda *args, **kwargs: [])
    monkeypatch.setattr(taxonomy_builder, "persist_taxonomy_edges", lambda context, pairs: len(pairs))
    monkeypatch.setattr(
        taxonomy_builder,
        "finalize_success",
        lambda context, stored, **kwargs: finalize_success_calls.append((stored, kwargs.get("mark_taxonomy_ready"))),
    )
    monkeypatch.setattr(taxonomy_builder, "update_job_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "update_taxonomy_status", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "add_job_event", lambda *args, **kwargs: None)
    monkeypatch.setattr(taxonomy_builder, "is_job_cancelled", lambda *args, **kwargs: False)

    taxonomy_builder.handle_build(
        MagicMock(),
        {
            "jobId": "job-1",
            "collectionId": "col-1",
            "taxonomyVersionId": "tax-1",
            "jobType": "FULL_PIPELINE",
        },
    )

    assert finalize_success_calls == [(1, False)]


def test_stored_graph_has_no_repeated_circular_or_redundant_edges(monkeypatch):
    ctx = _ctx(global_selector_enabled=False)
    ctx.settings.max_depth = 3
    found = [
        _edge("vehicle", "car"),
        _edge("vehicle", "car", 0.9),
        _edge("car", "electric car"),
        _edge("vehicle", "electric car"),
        _edge("electric car", "vehicle", 0.6),
    ]
    state = SimpleNamespace(candidate_logs=[], ranker_enabled=False, unique_pairs=found, selector_stats=None)
    stored = []
    monkeypatch.setattr(taxonomy_builder, "load_build_context", lambda *args, **kwargs: ctx)
    monkeypatch.setattr(taxonomy_builder, "persist_taxonomy_edges", lambda context, pairs: stored.extend(pairs) or len(pairs))
    monkeypatch.setattr(taxonomy_builder, "build_initial_state", lambda *args, **kwargs: state)
    monkeypatch.setattr(taxonomy_builder, "check_quality_gate", lambda *args, **kwargs: [])
    monkeypatch.setattr(taxonomy_builder, "is_job_cancelled", lambda *args, **kwargs: False)
    monkeypatch.setattr(taxonomy_builder, "apply_synthetic_parent_induction", lambda *args, **kwargs: {"enabled": False})
    for name in (
        "build_all_relation_candidates",
        "apply_connectivity_expansion",
        "run_postprocess_and_recovery",
        "persist_edge_candidates",
        "finalize_success",
        "update_job_status",
        "update_taxonomy_status",
        "add_job_event",
    ):
        monkeypatch.setattr(taxonomy_builder, name, lambda *args, **kwargs: None)

    taxonomy_builder.handle_build(MagicMock(), {"jobId": "job-1", "collectionId": "col-1", "taxonomyVersionId": "tax-1"})

    assert [(edge["hypernym"], edge["hyponym"], edge["score"]) for edge in stored] == [
        ("vehicle", "car", 0.9),
        ("car", "electric car", 0.8),
    ]
