from __future__ import annotations

from dataclasses import dataclass

from app.pipeline.taxonomy_build.assembly_constraints import low_trust_repair_profile
from app.pipeline.taxonomy_build.quality_objective import LOW_TRUST_METHODS
from app.pipeline.taxonomy_build.stage_c_types import StageCCandidate


@dataclass
class RepairBudgetState:
    max_edges: int
    used: int = 0
    accepted: int = 0
    rejected: int = 0

    def has_budget(self) -> bool:
        return self.used < self.max_edges


def repair_profile(ctx, candidate: StageCCandidate) -> str:
    method = candidate.method.lower()
    if method not in LOW_TRUST_METHODS:
        return "not_repair"
    features = candidate.feature_vector
    if float(features.get("llm_decision_reject", 0.0) or 0.0) >= 1.0 and float(features.get("llm_hard_reject", 0.0) or 0.0) >= 1.0:
        return "llm_hard_reject"
    if float(features.get("llm_decision_accept", 0.0) or 0.0) >= 1.0:
        return "llm_accepted_repair"
    profile = low_trust_repair_profile(ctx, candidate.parent, candidate.child, features)
    ranker = float(features.get("ranker_score", 0.0) or 0.0)
    if bool(profile["child_contains_parent"]) and float(profile["lexical"]) >= 0.45:
        return "safe_lexical_containment"
    if ranker >= 0.78 and float(profile["semantic"]) >= 0.70:
        return "high_ranker_high_semantic"
    if bool(profile["family_support"]) and bool(profile["bridge_safe"]):
        return "family_bridge"
    if method == "component_anchor_bridge":
        return "low_trust_anchor_reject"
    return "semantic_related_not_taxonomic_reject"


def allow_repair_candidate(ctx, candidate: StageCCandidate, budget: RepairBudgetState) -> tuple[bool, str]:
    method = candidate.method.lower()
    if method not in LOW_TRUST_METHODS:
        return True, "not_repair"
    profile = repair_profile(ctx, candidate)
    if profile in {"llm_hard_reject", "low_trust_anchor_reject", "semantic_related_not_taxonomic_reject"}:
        budget.rejected += 1
        return False, profile
    if (
        bool(getattr(ctx.settings, "llm_edge_judge_enabled", False))
        and profile not in {"safe_lexical_containment", "llm_accepted_repair"}
        and float(candidate.feature_vector.get("llm_decision_accept", 0.0) or 0.0) < 1.0
    ):
        budget.rejected += 1
        return False, "repair_requires_llm_accept"
    if not budget.has_budget():
        budget.rejected += 1
        return False, "repair_budget_exhausted"
    budget.used += 1
    budget.accepted += 1
    return True, profile
