from types import SimpleNamespace

from app.pipeline.taxonomy_build.quality_objective import (
    candidate_from_pool_item,
    evaluate_candidate,
    graph_state,
    is_generic_parent,
)


def _ctx():
    return SimpleNamespace(
        settings=SimpleNamespace(
            stage_c_generic_edge_ratio_target=0.30,
            stage_c_low_trust_ratio_target=0.08,
            quality_thresholds={"max_hubness": 6.0},
        )
    )


def test_candidate_from_pool_item_normalizes_edge_payload():
    item = {
        "edge": {
            "hypernym": "palm",
            "hyponym": "palm model",
            "score": 0.91,
            "evidence": {"method": "component_bridge"},
        },
        "feature_vector": {"ranker_score": 0.9},
        "decisions": ["accepted"],
        "source_set": ["test"],
    }

    candidate = candidate_from_pool_item(item)

    assert candidate.parent == "palm"
    assert candidate.child == "palm model"
    assert candidate.method == "component_bridge"
    assert candidate.feature_vector["ranker_score"] == 0.9


def test_objective_rewards_connectivity_and_penalizes_generic_parent():
    ctx = _ctx()
    nodes = ["model", "palm", "palm model"]
    state = graph_state(
        [{"hypernym": "model", "hyponym": "palm", "score": 0.9, "evidence": {"method": "backbone_root"}}],
        nodes,
    )
    specific = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "palm",
                "hyponym": "palm model",
                "score": 0.91,
                "evidence": {"method": "component_bridge"},
            },
            "feature_vector": {
                "ranker_score": 0.92,
                "semantic_similarity": 0.82,
                "lexical_similarity": 0.60,
            },
        }
    )
    generic = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "model",
                "hyponym": "palm model",
                "score": 0.95,
                "evidence": {"method": "backbone_root"},
            },
            "feature_vector": {},
        }
    )

    specific_score = evaluate_candidate(ctx, state, specific)
    generic_score = evaluate_candidate(ctx, state, generic)

    assert is_generic_parent("model") is True
    assert specific_score.lcr_delta > 0
    assert specific_score.objective_delta > generic_score.objective_delta
    assert generic_score.generic_penalty > 0


def test_objective_blocks_cycles():
    ctx = _ctx()
    state = graph_state(
        [{"hypernym": "model", "hyponym": "palm model", "score": 0.9, "evidence": {"method": "hearst"}}],
        ["model", "palm model"],
    )
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "palm model",
                "hyponym": "model",
                "score": 0.9,
                "evidence": {"method": "hearst"},
            },
            "feature_vector": {},
        }
    )

    objective = evaluate_candidate(ctx, state, candidate)

    assert objective.selection_reason == "blocked_by_cycle"
    assert objective.cycle_penalty == 1.0
    assert objective.objective_delta < 0

