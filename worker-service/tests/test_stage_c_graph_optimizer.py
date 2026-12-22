from types import SimpleNamespace

from app.pipeline.taxonomy_build.graph_optimizer import hybrid_merge_graph, optimize_graph
from app.pipeline.taxonomy_build.quality_objective import candidate_from_pool_item


def _ctx(**overrides):
    settings = SimpleNamespace(
        selector_max_edges_factor=1.0,
        stage_c_repair_budget=2,
        stage_c_min_edge_score=0.58,
        stage_c_min_ranker_score=0.60,
        selector_parent_cap=6,
        target_largest_component_ratio=0.90,
        stage_c_generic_edge_ratio_target=0.30,
        stage_c_low_trust_ratio_target=0.08,
        quality_thresholds={"max_hubness": 6.0},
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    return SimpleNamespace(
        settings=settings,
        concept_labels=["model", "palm", "palm model"],
        family_map={
            "model": ("model",),
            "palm": ("model", "palm"),
            "palm model": ("model", "palm"),
        },
        primary_family_by_concept={
            "model": "model",
            "palm": "palm",
            "palm model": "palm",
        },
        backbone_roots=("model",),
    )


def _candidate(parent, child, score, method="hearst", **features):
    return candidate_from_pool_item(
        {
            "edge": {
                "hypernym": parent,
                "hyponym": child,
                "score": score,
                "evidence": {"method": method},
            },
            "method": method,
            "feature_vector": dict(features),
        }
    )


def test_graph_optimizer_prefers_specific_parent_over_generic_candidate():
    ctx = _ctx()
    seed = [
        {"hypernym": "model", "hyponym": "palm", "score": 0.92, "evidence": {"method": "backbone_root"}}
    ]
    candidates = [
        _candidate("model", "palm model", 0.96, "backbone_root"),
        _candidate(
            "palm",
            "palm model",
            0.91,
            "component_bridge",
            ranker_score=0.94,
            semantic_similarity=0.84,
            lexical_similarity=0.61,
            child_contains_parent_tokens=1.0,
        ),
    ]

    selected, stats, decisions = optimize_graph(ctx, candidates, seed)

    keys = {(edge["hypernym"], edge["hyponym"]) for edge in selected}
    assert ("palm", "palm model") in keys
    assert ("model", "palm model") not in keys
    assert stats["final_lcr"] == 1.0
    assert any(decision.decision == "accepted" for decision in decisions)


def test_graph_optimizer_rejects_cycles_and_respects_repair_budget():
    ctx = _ctx(stage_c_repair_budget=0)
    seed = [
        {"hypernym": "model", "hyponym": "palm", "score": 0.92, "evidence": {"method": "backbone_root"}}
    ]
    candidates = [
        _candidate("palm", "model", 0.99, "hearst"),
        _candidate(
            "palm",
            "palm model",
            0.91,
            "component_bridge",
            ranker_score=0.94,
            semantic_similarity=0.84,
            lexical_similarity=0.61,
            child_contains_parent_tokens=1.0,
        ),
    ]

    selected, _stats, decisions = optimize_graph(ctx, candidates, seed)

    keys = {(edge["hypernym"], edge["hyponym"]) for edge in selected}
    reasons = {decision.reason for decision in decisions}
    assert ("palm", "model") not in keys
    assert ("palm", "palm model") not in keys
    assert "repair_budget_exhausted" in reasons


def test_repair_edge_that_the_judge_has_not_accepted_is_left_out():
    seed = [{"hypernym": "model", "hyponym": "palm", "score": 0.92, "evidence": {"method": "backbone_root"}}]
    signals = {"ranker_score": 0.94, "semantic_similarity": 0.84, "lexical_similarity": 0.2}
    pool = [
        _candidate("model", "palm", 0.92, "backbone_root"),
        _candidate("palm", "palm model", 0.91, "component_bridge", **signals),
    ]

    for build in (optimize_graph, hybrid_merge_graph):
        with_judge, stats, decisions = build(_ctx(llm_edge_judge_enabled=True), pool, seed)
        without_judge, _stats, _decisions = build(_ctx(llm_edge_judge_enabled=False), pool, seed)

        assert [(edge["hypernym"], edge["hyponym"]) for edge in with_judge] == [("model", "palm")]
        assert "repair_requires_llm_accept" in {decision.reason for decision in decisions}
        assert stats["repair_budget_used"] == 0
        assert len(without_judge) == 2


def test_hybrid_merge_with_no_budget_adds_nothing():
    seed = [{"hypernym": "model", "hyponym": "palm", "score": 0.92, "evidence": {"method": "backbone_root"}}]

    selected, stats, _decisions = hybrid_merge_graph(_ctx(stage_c_repair_budget=0), [_candidate("palm", "palm model", 0.91)], seed)

    assert len(selected) == 1
    assert stats["hybrid_added"] == 0


def test_hybrid_merge_adds_structural_bridge_on_top_of_baseline():
    ctx = SimpleNamespace(
        settings=SimpleNamespace(
            selector_max_edges_factor=1.0,
            stage_c_repair_budget=2,
            stage_c_min_edge_score=0.58,
            stage_c_min_ranker_score=0.60,
            selector_parent_cap=6,
            selector_min_bridge_score=0.54,
            target_largest_component_ratio=0.90,
            stage_c_generic_edge_ratio_target=0.30,
            stage_c_low_trust_ratio_target=0.08,
            quality_thresholds={"max_hubness": 6.0},
            enable_hypernym_ranker=True,
            hypernym_ranker_min_score=0.60,
            llm_edge_judge_enabled=False,
        ),
        concept_labels=["model", "palm", "reward", "reward modeling"],
        family_map={
            "model": ("model",),
            "palm": ("model", "palm"),
            "reward": ("reward",),
            "reward modeling": ("reward",),
        },
        primary_family_by_concept={
            "model": "model",
            "palm": "palm",
            "reward": "reward",
            "reward modeling": "reward",
        },
        backbone_roots=("model", "reward"),
    )
    baseline = [
        {"hypernym": "model", "hyponym": "palm", "score": 0.92, "evidence": {"method": "backbone_root"}},
        {"hypernym": "reward", "hyponym": "reward modeling", "score": 0.90, "evidence": {"method": "backbone_root"}},
    ]
    bridge = _candidate(
        "palm",
        "reward",
        0.84,
        "component_bridge",
        ranker_score=0.86,
        semantic_similarity=0.78,
        lexical_similarity=0.22,
        cooccurrence_support=0.01,
    )

    selected, stats, decisions = hybrid_merge_graph(ctx, [bridge], baseline)

    keys = {(edge["hypernym"], edge["hyponym"]) for edge in selected}
    assert ("palm", "reward") in keys
    assert stats["hybrid_added"] == 1
    assert stats["final_lcr"] == 1.0
    assert any(decision.reason == "hybrid_added" for decision in decisions)


def test_hybrid_merge_allows_high_confidence_llm_cross_family_bridge():
    ctx = SimpleNamespace(
        settings=SimpleNamespace(
            selector_max_edges_factor=1.0,
            stage_c_repair_budget=2,
            stage_c_min_edge_score=0.58,
            stage_c_min_ranker_score=0.60,
            selector_parent_cap=6,
            selector_min_bridge_score=0.54,
            target_largest_component_ratio=0.90,
            stage_c_generic_edge_ratio_target=0.30,
            stage_c_low_trust_ratio_target=0.08,
            quality_thresholds={"max_hubness": 6.0},
            enable_hypernym_ranker=False,
            llm_edge_judge_enabled=True,
            stage_c_llm_validate_planned_edges_enabled=True,
        ),
        concept_labels=["prompt", "system prompt", "reward", "reward modeling"],
        family_map={
            "prompt": ("prompt",),
            "system prompt": ("prompt",),
            "reward": ("reward",),
            "reward modeling": ("reward",),
        },
        primary_family_by_concept={
            "prompt": "prompt",
            "system prompt": "prompt",
            "reward": "reward",
            "reward modeling": "reward",
        },
        backbone_roots=("prompt", "reward"),
    )
    baseline = [
        {"hypernym": "prompt", "hyponym": "system prompt", "score": 0.92, "evidence": {"method": "backbone_root"}},
        {"hypernym": "reward", "hyponym": "reward modeling", "score": 0.90, "evidence": {"method": "backbone_root"}},
    ]
    bridge = _candidate(
        "prompt",
        "reward modeling",
        0.86,
        "llm_cluster_plan",
        semantic_similarity=0.86,
        llm_decision_accept=1.0,
        llm_confidence=0.86,
        stage_c_llm_validated=1.0,
    )

    selected, stats, _decisions = hybrid_merge_graph(ctx, [bridge], baseline)

    keys = {(edge["hypernym"], edge["hyponym"]) for edge in selected}
    assert ("prompt", "reward modeling") in keys
    assert stats["hybrid_added"] == 1
    assert stats["final_lcr"] == 1.0
