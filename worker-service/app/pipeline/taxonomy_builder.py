"""
Taxonomy Builder handler.
Orchestrates relation sources, optional post-processing, quality gates, and DB writes.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.job_helper import (
    add_job_event,
    is_job_cancelled,
    update_job_status,
    update_taxonomy_status,
)
from app.pipeline.taxonomy_build.build_context import load_build_context
from app.pipeline.taxonomy_build.edge_selector import apply_global_edge_selector
from app.pipeline.taxonomy_build.stage_c_orchestrator import apply_stage_c_global_optimizer
from app.pipeline.taxonomy_build.synthetic_parent_induction import apply_synthetic_parent_induction
from app.pipeline.taxonomy_build.build_expansion import apply_connectivity_expansion
from app.pipeline.taxonomy_build.build_generation import build_all_relation_candidates, build_initial_state
from app.pipeline.taxonomy_build.build_persistence import (
    finalize_empty,
    finalize_success,
    persist_edge_candidates,
    persist_taxonomy_edges,
)
from app.pipeline.taxonomy_build.build_recovery_quality import (
    check_quality_gate,
    run_postprocess_and_recovery,
)
from app.pipeline.taxonomy_build.graph_metrics import dedupe_pairs
from app.pipeline.taxonomy_quality import drop_redundant_edges, limit_depth, remove_cycles


def handle_build(session: Session, msg: dict) -> None:
    """Build taxonomy hierarchy."""
    job_id = str(msg.get("jobId") or msg.get("job_id"))
    collection_id = str(msg.get("collectionId") or msg.get("collection_id"))
    taxonomy_version_id = str(msg.get("taxonomyVersionId") or msg.get("taxonomy_version_id"))
    params = msg.get("params", {})
    job_type = str(msg.get("jobType") or msg.get("job_type") or "").strip().upper()
    terminal_build_stage = job_type in {"", "TAXONOMY"}

    update_job_status(session, job_id, "RUNNING", progress=0)
    update_taxonomy_status(session, taxonomy_version_id, "RUNNING")
    add_job_event(session, job_id, "INFO", "Taxonomy build started")

    ctx = load_build_context(session, job_id, collection_id, taxonomy_version_id, params)
    if not ctx.concepts:
        finalize_empty(ctx, "No concepts found — skipping build", mark_taxonomy_ready=terminal_build_stage)
        return

    all_pairs = build_all_relation_candidates(ctx)
    if is_job_cancelled(session, job_id):
        return

    state = build_initial_state(ctx, all_pairs)
    apply_connectivity_expansion(ctx, state)
    run_postprocess_and_recovery(ctx, state)
    synthetic_stats = None
    if not state.unique_pairs:
        synthetic_stats = apply_synthetic_parent_induction(ctx, state)
        if synthetic_stats.get("enabled") and synthetic_stats.get("added_edges", 0):
            add_job_event(
                ctx.session,
                ctx.job_id,
                "INFO",
                "Synthetic parent induction: "
                + f"created_parents={synthetic_stats.get('created_parents', 0)}, "
                + f"added_edges={synthetic_stats.get('added_edges', 0)}, "
                + f"clusters={synthetic_stats.get('clusters', 0)}",
            )
        if not state.unique_pairs:
            candidate_logs_stored = persist_edge_candidates(ctx, state.candidate_logs)
            if candidate_logs_stored:
                add_job_event(
                    ctx.session,
                    ctx.job_id,
                    "INFO",
                    f"Candidate edge logs persisted before empty finalize: {candidate_logs_stored}",
                )
            finalize_empty(ctx, "No taxonomy relations found", mark_taxonomy_ready=terminal_build_stage)
            return
    if bool(getattr(ctx.settings, "enable_stage_c_global_optimizer", False)):
        try:
            selector_stats = apply_stage_c_global_optimizer(ctx, state)
            state.selector_stats = selector_stats
            add_job_event(
                ctx.session,
                ctx.job_id,
                "INFO",
                "Stage C global optimizer: "
                + f"pool={selector_stats.get('pool_size', 0)}, "
                + f"selected={selector_stats.get('selected', len(state.unique_pairs))}, "
                + f"lcr={selector_stats.get('final_lcr', 'n/a')}, "
                + f"coverage={selector_stats.get('final_coverage', 'n/a')}, "
                + f"fallback={str(bool(selector_stats.get('fallback', False))).lower()}",
            )
        except Exception as exc:
            add_job_event(
                ctx.session,
                ctx.job_id,
                "WARN",
                f"Stage C global optimizer failed, fallback to pre-selector graph: {exc}",
            )
    elif ctx.settings.global_selector_enabled:
        try:
            selector_stats = apply_global_edge_selector(ctx, state)
            state.selector_stats = selector_stats
            add_job_event(
                ctx.session,
                ctx.job_id,
                "INFO",
                "Global selector: "
                + f"pool={selector_stats.get('pool_size', 0)}, "
                + f"selected={selector_stats.get('selected', len(state.unique_pairs))}, "
                + f"lcr={selector_stats.get('final_lcr', 'n/a')}, "
                + f"fallback={str(bool(selector_stats.get('fallback', False))).lower()}",
            )
        except Exception as exc:
            add_job_event(
                ctx.session,
                ctx.job_id,
                "WARN",
                f"Global selector failed, fallback to pre-selector graph: {exc}",
            )
    if synthetic_stats is None:
        synthetic_stats = apply_synthetic_parent_induction(ctx, state)
    if synthetic_stats.get("enabled") and synthetic_stats.get("added_edges", 0):
        add_job_event(
            ctx.session,
            ctx.job_id,
            "INFO",
            "Synthetic parent induction: "
            + f"created_parents={synthetic_stats.get('created_parents', 0)}, "
            + f"added_edges={synthetic_stats.get('added_edges', 0)}, "
            + f"clusters={synthetic_stats.get('clusters', 0)}",
        )
    candidate_logs_stored = persist_edge_candidates(ctx, state.candidate_logs)
    add_job_event(
        ctx.session,
        ctx.job_id,
        "INFO",
        f"Candidate edge logs persisted: {candidate_logs_stored}, "
        f"threshold_profile={ctx.threshold_profile_id or 'none'}, "
        f"ranker_enabled={str(state.ranker_enabled).lower()}",
    )

    # Every stage above may add edges, so the shape is settled once, here.
    state.unique_pairs = limit_depth(
        drop_redundant_edges(remove_cycles(dedupe_pairs(state.unique_pairs))), ctx.settings.max_depth
    )
    if is_job_cancelled(session, job_id):  # the model calls above can take minutes
        return
    violations = check_quality_gate(ctx, state)
    if violations:
        add_job_event(ctx.session, ctx.job_id, "WARN", "Quality gate violations: " + "; ".join(violations))
        if ctx.settings.enforce_quality_gate:
            update_taxonomy_status(ctx.session, ctx.taxonomy_version_id, "FAILED")
            update_job_status(
                ctx.session,
                ctx.job_id,
                "FAILED",
                progress=100,
                error_message="Quality gate failed: " + "; ".join(violations),
            )
            return

    add_job_event(ctx.session, ctx.job_id, "INFO", f"After post-processing: {len(state.unique_pairs)} edges")
    update_job_status(ctx.session, ctx.job_id, "RUNNING", progress=80)

    stored = persist_taxonomy_edges(ctx, state.unique_pairs)
    finalize_success(ctx, stored, mark_taxonomy_ready=terminal_build_stage)
