from __future__ import annotations

from collections import Counter, defaultdict

from app.pipeline.term_extraction_cleaning import concept_quality_flags
from app.pipeline.taxonomy_build.assembly_constraints import allow_cross_family_edge
from app.pipeline.taxonomy_build.graph_metrics import (
    coverage_from_pairs,
    dedupe_pairs,
    edge_key,
    largest_component_ratio_from_pairs,
)
from app.pipeline.taxonomy_build.quality_objective import (
    evaluate_candidate,
    graph_state,
    is_generic_parent,
)
from app.pipeline.taxonomy_build.quality_objective import LOW_TRUST_METHODS
from app.pipeline.taxonomy_build.repair_budget import RepairBudgetState, allow_repair_candidate, repair_profile
from app.pipeline.taxonomy_build.stage_c_types import StageCCandidate, StageCSelectionDecision
from app.pipeline.taxonomy_quality import remove_cycles


def optimize_graph(ctx, candidates: list[StageCCandidate], seed_edges: list[dict]) -> tuple[list[dict], dict, list[StageCSelectionDecision]]:
    nodes = list(getattr(ctx, "concept_labels", ()))
    max_edges = min(
        len(candidates),
        max(len(seed_edges), int(max(8, round(len(nodes) * float(getattr(ctx.settings, "selector_max_edges_factor", 0.90)))))),
    )
    selected = dedupe_pairs(list(seed_edges))
    selected_keys = {edge_key(edge) for edge in selected}
    child_parent: dict[str, str] = {
        str(edge.get("hyponym", "") or ""): str(edge.get("hypernym", "") or "")
        for edge in selected
    }
    out_degree = Counter(str(edge.get("hypernym", "") or "") for edge in selected)
    decisions: list[StageCSelectionDecision] = []
    repair_budget = RepairBudgetState(
        max_edges=max(0, int(getattr(ctx.settings, "stage_c_repair_budget", 6)))
    )
    candidate_by_key = {(candidate.parent, candidate.child): candidate for candidate in candidates}

    ranked = sorted(
        candidates,
        key=lambda candidate: (
            float(candidate.feature_vector.get("stage_c_objective_delta", -99.0) or -99.0),
            float(candidate.feature_vector.get("ranker_score", 0.0) or 0.0),
            candidate.score,
        ),
        reverse=True,
    )
    while len(selected) < max_edges:
        state = graph_state(selected, nodes)
        best: tuple[StageCCandidate, object] | None = None
        for candidate in ranked:
            key = (candidate.parent, candidate.child)
            if key in selected_keys:
                continue
            reason = _candidate_block_reason(ctx, candidate, selected, child_parent, out_degree)
            objective = evaluate_candidate(ctx, state, candidate)
            if reason:
                decisions.append(StageCSelectionDecision(candidate, "rejected", reason, objective))
                selected_keys.add(key)
                continue
            repair_reason = _repair_block_reason(ctx, candidate, repair_budget)
            if repair_reason:
                decisions.append(StageCSelectionDecision(candidate, "rejected", repair_reason, objective))
                selected_keys.add(key)
                continue
            if objective.objective_delta <= 0 and not _connectivity_exception(ctx, state, candidate, objective):
                decisions.append(StageCSelectionDecision(candidate, "rejected", "non_positive_objective", objective))
                selected_keys.add(key)
                continue
            if best is None or objective.objective_delta > best[1].objective_delta:
                best = (candidate, objective)
        if best is None:
            break
        candidate, objective = best
        selected_keys.add((candidate.parent, candidate.child))
        allowed, reason = allow_repair_candidate(ctx, candidate, repair_budget)
        if not allowed:
            decisions.append(StageCSelectionDecision(candidate, "rejected", reason, objective))
            continue
        selected.append(_edge_with_stage_c_evidence(candidate, objective, "selected"))
        child_parent[candidate.child] = candidate.parent
        out_degree[candidate.parent] += 1
        decisions.append(StageCSelectionDecision(candidate, "accepted", "selected", objective))

    selected = remove_cycles(dedupe_pairs(selected))
    stats = {
        "selected": len(selected),
        "candidate_count": len(candidates),
        "final_coverage": round(coverage_from_pairs(selected, nodes), 4),
        "final_lcr": round(largest_component_ratio_from_pairs(selected, nodes), 4),
        "repair_budget_used": repair_budget.used,
        "repair_budget_accepted": repair_budget.accepted,
        "repair_budget_rejected": repair_budget.rejected,
        "method_mix": dict(Counter(_method(edge, candidate_by_key) for edge in selected)),
    }
    return selected, stats, decisions


def hybrid_merge_graph(ctx, candidates: list[StageCCandidate], baseline_edges: list[dict]) -> tuple[list[dict], dict, list[StageCSelectionDecision]]:
    nodes = list(getattr(ctx, "concept_labels", ()))
    selected = dedupe_pairs(list(baseline_edges))
    selected_keys = {edge_key(edge) for edge in selected}
    child_parent: dict[str, str] = {
        str(edge.get("hyponym", "") or ""): str(edge.get("hypernym", "") or "")
        for edge in selected
    }
    out_degree = Counter(str(edge.get("hypernym", "") or "") for edge in selected)
    repair_budget = RepairBudgetState(
        max_edges=max(0, int(getattr(ctx.settings, "stage_c_repair_budget", 6)))
    )
    decisions: list[StageCSelectionDecision] = []
    added = 0
    candidate_by_key = {(candidate.parent, candidate.child): candidate for candidate in candidates}

    while added < repair_budget.max_edges:
        state = graph_state(selected, nodes)
        best: tuple[StageCCandidate, object] | None = None
        best_utility = -999.0
        for candidate in candidates:
            key = (candidate.parent, candidate.child)
            if key in selected_keys:
                continue
            objective = evaluate_candidate(ctx, state, candidate)
            reason = _hybrid_block_reason(
                ctx,
                candidate,
                selected,
                child_parent,
                out_degree,
                objective,
                repair_budget,
            )
            if reason:
                continue
            utility = objective.objective_delta + (1.50 * objective.lcr_delta) + (0.75 * objective.coverage_delta)
            if candidate.method.lower() in LOW_TRUST_METHODS:
                utility -= 0.02
            if utility > best_utility:
                best = (candidate, objective)
                best_utility = utility
        if best is None:
            break
        candidate, objective = best
        selected_keys.add((candidate.parent, candidate.child))
        allowed, reason = allow_repair_candidate(ctx, candidate, repair_budget)
        if not allowed:
            decisions.append(StageCSelectionDecision(candidate, "rejected", reason, objective))
            continue
        selected.append(_edge_with_stage_c_evidence(candidate, objective, "hybrid_added"))
        child_parent.setdefault(candidate.child, candidate.parent)
        out_degree[candidate.parent] += 1
        decisions.append(StageCSelectionDecision(candidate, "accepted", "hybrid_added", objective))
        added += 1

    selected = remove_cycles(dedupe_pairs(selected))
    stats = {
        "selected": len(selected),
        "candidate_count": len(candidates),
        "hybrid_added": added,
        "final_coverage": round(coverage_from_pairs(selected, nodes), 4),
        "final_lcr": round(largest_component_ratio_from_pairs(selected, nodes), 4),
        "repair_budget_used": repair_budget.used,
        "repair_budget_accepted": repair_budget.accepted,
        "repair_budget_rejected": repair_budget.rejected,
        "method_mix": dict(Counter(_method(edge, candidate_by_key) for edge in selected)),
    }
    return selected, stats, decisions


def _hybrid_block_reason(
    ctx,
    candidate: StageCCandidate,
    selected: list[dict],
    child_parent: dict[str, str],
    out_degree: Counter,
    objective,
    repair_budget: RepairBudgetState,
) -> str | None:
    if objective.cycle_penalty > 0.0:
        return "blocked_by_cycle"
    if objective.coverage_delta <= 0.0 and objective.lcr_delta <= 0.0 and objective.objective_delta <= 0.0:
        return "no_structural_gain"
    score_floor = float(getattr(ctx.settings, "stage_c_min_edge_score", 0.58))
    if objective.lcr_delta > 0.0:
        score_floor = min(score_floor, float(getattr(ctx.settings, "selector_min_bridge_score", 0.54)))
    if candidate.score < score_floor:
        return "score_below_stage_c_floor"
    ranker = candidate.feature_vector.get("ranker_score")
    if ranker is not None and float(ranker or 0.0) > 0.0 and float(ranker or 0.0) < float(getattr(ctx.settings, "stage_c_min_ranker_score", 0.60)):
        return "ranker_below_stage_c_floor"
    if concept_quality_flags(candidate.parent) - {"weak_single_anchor"}:
        return "hard_parent_quality_flags"
    if concept_quality_flags(candidate.child) - {"weak_single_anchor"}:
        return "hard_child_quality_flags"
    existing_parent = child_parent.get(candidate.child)
    if existing_parent and objective.lcr_delta <= 0.0 and not _should_replace_parent(ctx, candidate, existing_parent):
        return "child_already_has_better_parent"
    if out_degree[candidate.parent] >= int(getattr(ctx.settings, "selector_parent_cap", 6)) and objective.lcr_delta <= 0.0:
        return "parent_cap"
    if not allow_cross_family_edge(
        ctx,
        candidate.parent,
        candidate.child,
        method=candidate.method,
        score=candidate.score,
        features=candidate.feature_vector,
        ranker_score=float(ranker) if ranker is not None else None,
    ) and not _allow_hybrid_cross_family_bridge(candidate, objective):
        return "family_incompatible"
    repair_reason = _repair_block_reason(ctx, candidate, repair_budget)
    if repair_reason:
        return repair_reason
    if objective.objective_delta <= 0.0 and objective.lcr_delta <= 0.0:
        return "non_positive_objective"
    return None


def _allow_hybrid_cross_family_bridge(candidate: StageCCandidate, objective) -> bool:
    if objective.lcr_delta <= 0.0:
        return False
    if candidate.method.lower() not in LOW_TRUST_METHODS:
        return False
    semantic = float(candidate.feature_vector.get("semantic_similarity", 0.0) or 0.0)
    lexical = float(candidate.feature_vector.get("lexical_similarity", 0.0) or 0.0)
    ranker = float(candidate.feature_vector.get("ranker_score", 0.0) or 0.0)
    if lexical >= 0.45 and semantic >= 0.70:
        return True
    if ranker >= 0.80 and semantic >= 0.72:
        return True
    return ranker <= 0.0 and semantic >= 0.84 and lexical >= 0.18


def _repair_block_reason(ctx, candidate: StageCCandidate, budget: RepairBudgetState) -> str | None:
    if candidate.method.lower() not in LOW_TRUST_METHODS:
        return None
    profile = repair_profile(ctx, candidate)
    if profile in {"llm_hard_reject", "low_trust_anchor_reject", "semantic_related_not_taxonomic_reject"}:
        return profile
    if not budget.has_budget():
        return "repair_budget_exhausted"
    return None


def _candidate_block_reason(ctx, candidate: StageCCandidate, selected: list[dict], child_parent: dict[str, str], out_degree: Counter) -> str | None:
    if candidate.score < float(getattr(ctx.settings, "stage_c_min_edge_score", 0.58)):
        return "score_below_stage_c_floor"
    ranker = candidate.feature_vector.get("ranker_score")
    if ranker is not None and float(ranker or 0.0) > 0.0 and float(ranker or 0.0) < float(getattr(ctx.settings, "stage_c_min_ranker_score", 0.60)):
        return "ranker_below_stage_c_floor"
    if concept_quality_flags(candidate.parent) - {"weak_single_anchor"}:
        return "hard_parent_quality_flags"
    if concept_quality_flags(candidate.child) - {"weak_single_anchor"}:
        return "hard_child_quality_flags"
    if child_parent.get(candidate.child) and not _should_replace_parent(ctx, candidate, child_parent[candidate.child]):
        return "child_already_has_better_parent"
    if out_degree[candidate.parent] >= int(getattr(ctx.settings, "selector_parent_cap", 6)) and not is_generic_parent(candidate.parent):
        return "parent_cap"
    if not allow_cross_family_edge(
        ctx,
        candidate.parent,
        candidate.child,
        method=candidate.method,
        score=candidate.score,
        features=candidate.feature_vector,
        ranker_score=float(ranker) if ranker is not None else None,
    ):
        return "family_incompatible"
    return None


def _should_replace_parent(ctx, candidate: StageCCandidate, existing_parent: str) -> bool:
    if is_generic_parent(existing_parent) and not is_generic_parent(candidate.parent):
        return True
    return False


def _connectivity_exception(ctx, state, candidate: StageCCandidate, objective) -> bool:
    if objective.lcr_delta <= 0.0:
        return False
    if candidate.score < float(getattr(ctx.settings, "selector_min_bridge_score", 0.54)):
        return False
    return state.largest_component_ratio < float(getattr(ctx.settings, "target_largest_component_ratio", 0.40))


def _edge_with_stage_c_evidence(candidate: StageCCandidate, objective, decision: str) -> dict:
    edge = dict(candidate.edge)
    evidence = edge.get("evidence") or {}
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        evidence = {}
    evidence = dict(evidence)
    evidence["stage_c"] = {
        "decision": decision,
        **objective.as_feature_vector(),
    }
    edge["evidence"] = evidence
    edge["score"] = round(float(edge.get("score", candidate.score) or candidate.score), 4)
    return edge


def _method(edge: dict, candidates: dict[tuple[str, str], StageCCandidate]) -> str:
    candidate = candidates.get((str(edge.get("hypernym", "") or ""), str(edge.get("hyponym", "") or "")))
    if candidate is not None:
        return candidate.method
    evidence = edge.get("evidence") or {}
    if isinstance(evidence, dict):
        return str(evidence.get("method") or "unknown")
    return "unknown"
