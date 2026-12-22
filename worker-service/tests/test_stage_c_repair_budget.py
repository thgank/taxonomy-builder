from types import SimpleNamespace

from app.pipeline.taxonomy_build.quality_objective import candidate_from_pool_item
from app.pipeline.taxonomy_build.repair_budget import RepairBudgetState, allow_repair_candidate, repair_profile


def _ctx():
    return SimpleNamespace(
        settings=SimpleNamespace(
            enable_hypernym_ranker=True,
            hypernym_ranker_min_score=0.60,
            llm_edge_judge_enabled=False,
        ),
        family_map={
            "palm": ("model", "palm"),
            "palm model": ("model", "palm"),
            "source models": ("model",),
            "alpaca flan": ("dataset",),
        },
        primary_family_by_concept={
            "palm": "palm",
            "palm model": "palm",
            "source models": "model",
            "alpaca flan": "dataset",
        },
        backbone_roots=("model",),
    )


def test_repair_budget_accepts_safe_lexical_containment():
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "palm",
                "hyponym": "palm model",
                "score": 0.93,
                "evidence": {"method": "component_bridge"},
            },
            "method": "component_bridge",
            "feature_vector": {
                "ranker_score": 0.95,
                "semantic_similarity": 0.86,
                "lexical_similarity": 0.62,
                "child_contains_parent_tokens": 1.0,
            },
        }
    )
    budget = RepairBudgetState(max_edges=1)

    allowed, reason = allow_repair_candidate(_ctx(), candidate, budget)

    assert repair_profile(_ctx(), candidate) == "safe_lexical_containment"
    assert allowed is True
    assert reason == "safe_lexical_containment"
    assert budget.used == 1


def test_repair_budget_rejects_low_trust_anchor_and_budget_exhaustion():
    anchor = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "source models",
                "hyponym": "alpaca flan",
                "score": 0.78,
                "evidence": {"method": "component_anchor_bridge"},
            },
            "method": "component_anchor_bridge",
            "feature_vector": {
                "ranker_score": 0.82,
                "semantic_similarity": 0.30,
                "lexical_similarity": 0.0,
                "child_contains_parent_tokens": 0.0,
            },
        }
    )
    accepted = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "palm",
                "hyponym": "palm model",
                "score": 0.93,
                "evidence": {"method": "component_bridge"},
            },
            "method": "component_bridge",
            "feature_vector": {
                "ranker_score": 0.95,
                "semantic_similarity": 0.86,
                "lexical_similarity": 0.62,
                "child_contains_parent_tokens": 1.0,
            },
        }
    )
    budget = RepairBudgetState(max_edges=0)

    allowed_anchor, anchor_reason = allow_repair_candidate(_ctx(), anchor, budget)
    allowed_budget, budget_reason = allow_repair_candidate(_ctx(), accepted, budget)

    assert allowed_anchor is False
    assert anchor_reason == "low_trust_anchor_reject"
    assert allowed_budget is False
    assert budget_reason == "repair_budget_exhausted"


def test_repair_budget_requires_llm_accept_for_ambiguous_repair_when_llm_enabled():
    ctx = _ctx()
    ctx.settings.llm_edge_judge_enabled = True
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "palm",
                "hyponym": "palm model",
                "score": 0.80,
                "evidence": {"method": "component_bridge"},
            },
            "method": "component_bridge",
            "feature_vector": {
                "ranker_score": 0.82,
                "semantic_similarity": 0.74,
                "lexical_similarity": 0.10,
            },
        }
    )
    budget = RepairBudgetState(max_edges=1)

    allowed, reason = allow_repair_candidate(ctx, candidate, budget)

    assert allowed is False
    assert reason == "repair_requires_llm_accept"
