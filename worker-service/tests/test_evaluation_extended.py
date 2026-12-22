from types import SimpleNamespace
import uuid

from app.pipeline.evaluation import (
    _compute_cross_lang_consistency,
    _compute_fragmentation_and_risk_metrics,
    _compute_graph_connectivity_metrics,
    _compute_manual_review_metrics,
    _compute_precision_proxy_metrics,
    _compute_quality_score_10,
    handle_evaluate,
)


def _concept(label: str, lang: str = "en"):
    return SimpleNamespace(
        id=uuid.uuid4(),
        canonical=label,
        lang=lang,
    )


def _edge(parent_id, child_id, score=0.8, approved=None, evidence=None):
    return SimpleNamespace(
        parent_concept_id=parent_id,
        child_concept_id=child_id,
        score=score,
        approved=approved,
        evidence=evidence if evidence is not None else [],
    )


def test_compute_graph_connectivity_metrics_reports_global_and_language_views():
    parent = _concept("energy systems", "en")
    child = _concept("battery storage", "en")
    orphan = _concept("grid balancing", "en")
    kk_parent = _concept("энергия жүйелері", "kk")
    kk_child = _concept("батарея сақтау", "kk")
    edges = [
        _edge(parent.id, child.id),
        _edge(kk_parent.id, kk_child.id),
    ]

    result = _compute_graph_connectivity_metrics(
        [parent, child, orphan, kk_parent, kk_child],
        edges,
        {str(parent.id), str(child.id), str(kk_parent.id), str(kk_child.id)},
    )

    assert result["all_concepts"]["denominator"] == 5
    assert result["all_concepts"]["largest_component_ratio"] > 0
    assert result["all_concepts"]["connected_concept_count"] == 4
    assert result["all_concepts"]["disconnected_concept_count"] == 1
    assert result["all_concepts"]["connected_largest_component_ratio"] == 0.5
    assert "en" in result["by_language"]
    assert result["by_language"]["kk"]["all_concepts"]["edge_count"] == 1


def test_compute_fragmentation_and_risk_metrics_detects_low_score_orientation_risk():
    parent = _concept("battery storage systems")
    child = _concept("battery storage")
    isolated = _concept("grid markets")
    edges = [_edge(parent.id, child.id, score=0.4)]
    concept_doc_sets = {
        str(parent.id): {"d1"},
        str(child.id): {"d1", "d2", "d3"},
    }

    result = _compute_fragmentation_and_risk_metrics(
        [parent, child, isolated],
        edges,
        concept_doc_sets,
    )

    assert result["component_count"] == 2
    assert result["nontrivial_component_count"] == 1
    assert result["isolated_components_count"] == 1
    assert result["isolated_component_ratio"] == 0.3333
    assert result["low_score_edge_count"] == 1
    assert result["orientation_risk_count"] == 1
    assert result["orientation_risk_examples"][0]["child"] == "battery storage"


def test_compute_manual_review_metrics_counts_approvals_and_rejections():
    edges = [
        _edge(uuid.uuid4(), uuid.uuid4(), approved=True),
        _edge(uuid.uuid4(), uuid.uuid4(), approved=False),
        _edge(uuid.uuid4(), uuid.uuid4(), approved=None),
    ]

    result = _compute_manual_review_metrics(edges)

    assert result["reviewed_edges"] == 2
    assert result["approved_edges"] == 1
    assert result["rejected_edges"] == 1
    assert result["manual_disagreement_rate"] == 0.5


def test_compute_cross_lang_consistency_flags_reverse_pairs_across_languages():
    en_parent = _concept("energy system", "en")
    en_child = _concept("battery storage", "en")
    ru_parent = _concept("battery storage", "ru")
    ru_child = _concept("energy system", "ru")
    edges = [
        _edge(en_parent.id, en_child.id),
        _edge(ru_parent.id, ru_child.id),
    ]

    result = _compute_cross_lang_consistency(
        [en_parent, en_child, ru_parent, ru_child],
        edges,
    )

    assert result["comparable_pairs"] == 2
    assert result["consistent_pairs"] == 0
    assert result["cross_lang_consistency"] == 0.0
    assert len(result["sample_conflicts"]) >= 1


def test_compute_precision_proxy_metrics_counts_llm_and_label_risks():
    parent = _concept("attention mechanisms")
    accepted_child = _concept("decoder attention")
    weak_parent = _concept("each model")
    weak_child = _concept("figure")
    repair_parent = _concept("stream attention")
    repair_child = _concept("input")
    rejected_parent = _concept("model families")
    rejected_child = _concept("small models")
    edges = [
        _edge(
            parent.id,
            accepted_child.id,
            evidence=[{"method": "hearst", "llm": {"decision": "accept"}}],
        ),
        _edge(
            weak_parent.id,
            weak_child.id,
            evidence=[{"method": "component_anchor_bridge", "low_trust_repair": True}],
        ),
        _edge(
            repair_parent.id,
            repair_child.id,
            evidence=[{"method": "connectivity_repair_fallback"}],
        ),
        _edge(
            rejected_parent.id,
            rejected_child.id,
            evidence=[{"method": "embedding_clustering", "llm": {"decision": "reject"}}],
        ),
        _edge(
            parent.id,
            repair_child.id,
            evidence=[
                {
                    "method": "component_bridge",
                    "stage_c": {"decision": "selected"},
                    "stage_c_promotion": {"old_parent": "model"},
                }
            ],
        ),
    ]

    result = _compute_precision_proxy_metrics(
        [
            parent,
            accepted_child,
            weak_parent,
            weak_child,
            repair_parent,
            repair_child,
            rejected_parent,
            rejected_child,
        ],
        edges,
    )

    assert result["llm_accept_selected_count"] == 1
    assert result["llm_reject_selected_count"] == 1
    assert result["low_trust_repair_edge_count"] == 3
    assert result["repair_without_llm_count"] == 3
    assert result["repair_without_llm_ratio"] == 1.0
    assert result["generic_label_edge_count"] == 3
    assert result["generic_label_edge_ratio"] == 0.6
    assert result["stage_c_selected_count"] == 1
    assert result["stage_c_promoted_count"] == 1
    assert result["stage_c_repair_selected_count"] == 1
    assert result["examples"]["generic_label_edges"]
    assert result["examples"]["stage_c_promotions"]


def test_compute_quality_score_10_combines_positive_and_negative_signals():
    score = _compute_quality_score_10(
        structural={"coverage_candidate_set": 0.9},
        graph_connectivity={"all_concepts": {"largest_component_ratio": 0.85, "hubness": 1.5}},
        risk={"fragmentation_index": 0.15, "low_score_edge_ratio": 0.1},
        manual_review={"manual_disagreement_rate": 0.05},
        precision_proxy={
            "llm_reject_selected_ratio": 0.0,
            "low_trust_repair_edge_ratio": 0.0,
            "repair_without_llm_ratio": 0.0,
            "generic_label_edge_ratio": 0.0,
            "llm_accept_selected_ratio": 0.3,
        },
    )

    assert 0 < score <= 10
    assert score > 7


def test_compute_quality_score_10_penalizes_precision_proxy_risks():
    common = dict(
        structural={"coverage_candidate_set": 0.9},
        graph_connectivity={"all_concepts": {"largest_component_ratio": 0.85, "hubness": 1.5}},
        risk={"fragmentation_index": 0.15, "low_score_edge_ratio": 0.1},
        manual_review={"manual_disagreement_rate": 0.05},
    )

    clean_score = _compute_quality_score_10(
        **common,
        precision_proxy={"generic_label_edge_ratio": 0.0},
    )
    risky_score = _compute_quality_score_10(
        **common,
        precision_proxy={
            "llm_reject_selected_ratio": 0.25,
            "low_trust_repair_edge_ratio": 0.5,
            "repair_without_llm_ratio": 1.0,
            "generic_label_edge_ratio": 0.5,
        },
    )

    assert risky_score < clean_score


def test_compute_quality_score_10_preserves_zero_low_score_ratio():
    common = dict(
        structural={"coverage_candidate_set": 0.6},
        graph_connectivity={
            "all_concepts": {
                "largest_component_ratio": 0.3,
                "connected_largest_component_ratio": 0.8,
                "hubness": 1.0,
            }
        },
        manual_review={"manual_disagreement_rate": 0.0},
        precision_proxy={"generic_label_edge_ratio": 0.0},
    )

    clean_score = _compute_quality_score_10(
        **common,
        risk={"fragmentation_index": 0.5, "low_score_edge_ratio": 0.0},
    )
    low_score_tail = _compute_quality_score_10(
        **common,
        risk={"fragmentation_index": 0.5, "low_score_edge_ratio": 1.0},
    )

    assert clean_score > low_score_tail


def test_compute_quality_score_10_rewards_connected_subgraph_cohesion():
    common = dict(
        structural={"coverage_candidate_set": 0.3},
        risk={"fragmentation_index": 0.7, "low_score_edge_ratio": 0.0},
        manual_review={"manual_disagreement_rate": 0.0},
        precision_proxy={"generic_label_edge_ratio": 0.0},
    )

    global_only_score = _compute_quality_score_10(
        **common,
        graph_connectivity={
            "all_concepts": {
                "largest_component_ratio": 0.2,
                "hubness": 1.0,
            }
        },
    )
    subgraph_aware_score = _compute_quality_score_10(
        **common,
        graph_connectivity={
            "all_concepts": {
                "largest_component_ratio": 0.2,
                "connected_largest_component_ratio": 0.8,
                "hubness": 1.0,
            }
        },
    )

    assert subgraph_aware_score > global_only_score


def test_compute_graph_connectivity_candidate_set_excludes_flagged_generic_anchors():
    parent = _concept("model")
    child = _concept("decoder model")
    edges = [_edge(parent.id, child.id)]

    result = _compute_graph_connectivity_metrics(
        [parent, child],
        edges,
        {str(child.id)},
    )

    assert result["candidate_concepts"]["denominator"] == 1
    assert result["candidate_concepts"]["largest_component_ratio"] == 0.0


class _FakeQuery:
    def __init__(self, *, all_result=None, first_result=None):
        self._all_result = all_result if all_result is not None else []
        self._first_result = first_result

    def filter(self, *_args, **_kwargs):
        return self

    def join(self, *_args, **_kwargs):
        return self

    def all(self):
        return self._all_result

    def first(self):
        return self._first_result


def test_handle_evaluate_marks_taxonomy_ready_via_helper(monkeypatch):
    taxonomy_version = SimpleNamespace(quality_metrics=None)
    session = SimpleNamespace(
        query=lambda *_args, **_kwargs: None,
        commit=lambda: None,
    )
    queries = iter(
        [
            _FakeQuery(all_result=[]),
            _FakeQuery(all_result=[]),
            _FakeQuery(all_result=[]),
            _FakeQuery(first_result=taxonomy_version),
        ]
    )
    session.query = lambda *_args, **_kwargs: next(queries)

    updates = []
    taxonomy_updates = []
    events = []
    monkeypatch.setattr(
        "app.pipeline.evaluation.update_job_status",
        lambda _session, _job_id, status, **kwargs: updates.append((status, kwargs)),
    )
    monkeypatch.setattr(
        "app.pipeline.evaluation.update_taxonomy_status",
        lambda _session, taxonomy_id, status: taxonomy_updates.append((taxonomy_id, status)),
    )
    monkeypatch.setattr(
        "app.pipeline.evaluation.add_job_event",
        lambda _session, _job_id, level, message: events.append((level, message)),
    )
    monkeypatch.setattr("app.pipeline.evaluation.is_job_cancelled", lambda *_args, **_kwargs: False)
    monkeypatch.setattr("app.pipeline.evaluation.is_low_quality_label", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(
        "app.pipeline.evaluation._compute_active_learning_metrics",
        lambda *_args, **_kwargs: {"sample_size": 0},
    )

    handle_evaluate(
        session,
        {
            "jobId": "job-1",
            "collectionId": "col-1",
            "taxonomyVersionId": "tax-1",
        },
    )

    assert taxonomy_version.quality_metrics is not None
    assert taxonomy_updates == [("tax-1", "READY")]
    assert any(status == "RUNNING" and kwargs.get("progress") == 100 for status, kwargs in updates)
    assert any("Evaluation complete" in message for _level, message in events)
