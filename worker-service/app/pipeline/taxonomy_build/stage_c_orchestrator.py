from __future__ import annotations

from app.job_helper import add_job_event
from app.pipeline.taxonomy_build.cluster_planner import annotate_candidate_clusters, trim_cluster_pools
from app.pipeline.taxonomy_build.edge_selector import _collect_candidate_pool, _selector_logs
from app.pipeline.taxonomy_build.graph_metrics import coverage_from_pairs, edge_key, largest_component_ratio_from_pairs
from app.pipeline.taxonomy_build.graph_optimizer import hybrid_merge_graph, optimize_graph
from app.pipeline.taxonomy_build.llm_cluster_planner import llm_edges_to_pool_items, plan_cluster_edges
from app.pipeline.taxonomy_build.quality_objective import annotate_pool_with_objective
from app.pipeline.taxonomy_build.specific_parent_promotion import promote_specific_parents


def apply_stage_c_global_optimizer(ctx, state) -> dict:
    pool = _collect_candidate_pool(ctx, state)
    if not pool:
        state.selector_stats = {"enabled": True, "stage_c": True, "pool_size": 0, "selected": len(state.unique_pairs)}
        return state.selector_stats

    baseline = list(state.unique_pairs)
    baseline_lcr = largest_component_ratio_from_pairs(baseline, ctx.concept_labels)
    baseline_coverage = coverage_from_pairs(baseline, ctx.concept_labels)
    candidates = annotate_pool_with_objective(ctx, pool, baseline)
    clusters = annotate_candidate_clusters(ctx, candidates)
    llm_edges = plan_cluster_edges(ctx, clusters, baseline_edges=baseline)
    if llm_edges:
        llm_pool = llm_edges_to_pool_items(llm_edges)
        pool.extend(llm_pool)
        candidates.extend(annotate_pool_with_objective(ctx, llm_pool, baseline))
        clusters = annotate_candidate_clusters(ctx, candidates)
    candidates = trim_cluster_pools(ctx, clusters)
    optimized, optimized_stats, optimized_decisions = optimize_graph(ctx, candidates, seed_edges=[])
    optimized, optimized_promotion_stats = promote_specific_parents(ctx, optimized, candidates)
    optimized_lcr = largest_component_ratio_from_pairs(optimized, ctx.concept_labels)
    optimized_coverage = coverage_from_pairs(optimized, ctx.concept_labels)

    selected = optimized
    stats = optimized_stats
    decisions = optimized_decisions
    promotion_stats = optimized_promotion_stats
    mode = "rebuild"
    final_lcr = optimized_lcr
    final_coverage = optimized_coverage

    if optimized_lcr + 1e-6 < baseline_lcr or optimized_coverage + 1e-6 < baseline_coverage:
        hybrid, hybrid_stats, hybrid_decisions = hybrid_merge_graph(ctx, candidates, baseline)
        hybrid, hybrid_promotion_stats = promote_specific_parents(ctx, hybrid, candidates)
        hybrid_lcr = largest_component_ratio_from_pairs(hybrid, ctx.concept_labels)
        hybrid_coverage = coverage_from_pairs(hybrid, ctx.concept_labels)
        if hybrid_lcr + 1e-6 >= baseline_lcr and hybrid_coverage + 1e-6 >= baseline_coverage:
            selected = hybrid
            stats = hybrid_stats
            decisions = hybrid_decisions
            promotion_stats = hybrid_promotion_stats
            mode = "hybrid_merge"
            final_lcr = hybrid_lcr
            final_coverage = hybrid_coverage
        else:
            mode = "fallback"

    if mode == "fallback":
        state.selector_stats = {
            "enabled": True,
            "stage_c": True,
            "fallback": True,
            "reason": "non_monotonic_regression",
            "pool_size": len(pool),
            "selected": len(baseline),
            "optimized_lcr": round(optimized_lcr, 4),
            "optimized_coverage": round(optimized_coverage, 4),
            "baseline_lcr": round(baseline_lcr, 4),
            "final_lcr": round(baseline_lcr, 4),
            "baseline_coverage": round(baseline_coverage, 4),
            "final_coverage": round(baseline_coverage, 4),
        }
        return state.selector_stats

    selected_keys = {edge_key(edge) for edge in selected}
    logs = _selector_logs(
        ctx,
        pool,
        selected_keys=selected_keys,
        score_floor=float(getattr(ctx.settings, "stage_c_min_edge_score", 0.58)),
    )
    _apply_decision_audit(logs, decisions)
    state.candidate_logs.extend(logs)
    state.unique_pairs = selected
    state.selector_stats = {
        "enabled": True,
        "stage_c": True,
        "fallback": False,
        "mode": mode,
        "pool_size": len(pool),
        "cluster_count": len(clusters),
        "llm_cluster_edges": len(llm_edges),
        "baseline_lcr": round(baseline_lcr, 4),
        "baseline_coverage": round(baseline_coverage, 4),
        "final_lcr": round(final_lcr, 4),
        "final_coverage": round(final_coverage, 4),
        "promoted": promotion_stats.get("promoted", 0),
        "promotion_examples": promotion_stats.get("examples", []),
        **stats,
    }
    add_job_event(
        ctx.session,
        ctx.job_id,
        "INFO",
        "Stage C optimizer diagnostics: "
        f"mode={mode}, pool={len(pool)}, clusters={len(clusters)}, selected={len(selected)}, "
        f"lcr={final_lcr:.3f}, coverage={final_coverage:.3f}, "
        f"promoted={promotion_stats.get('promoted', 0)}, "
        f"llm_cluster_edges={len(llm_edges)}, "
        f"hybrid_added={stats.get('hybrid_added', 0)}, "
        f"repair_budget_used={stats.get('repair_budget_used', 0)}",
    )
    return state.selector_stats


def _apply_decision_audit(logs: list[dict], decisions) -> None:
    by_key = {
        (decision.candidate.parent, decision.candidate.child): decision
        for decision in decisions
    }
    for log in logs:
        decision = by_key.get((log.get("parent_label"), log.get("child_label")))
        if decision is None:
            continue
        fv = dict(log.get("feature_vector") or {})
        fv.update(decision.objective.as_feature_vector())
        fv["stage_c_decision"] = decision.decision
        fv["stage_c_reason"] = decision.reason
        log["feature_vector"] = fv
        if decision.decision == "rejected":
            log["rejection_reason"] = decision.reason
