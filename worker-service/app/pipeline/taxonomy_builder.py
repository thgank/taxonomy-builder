"""
Taxonomy build stage: terms -> tree.

- taxonomy_build.text_relations: is-a relations that the texts and the names of the terms state
- lexicon, word_senses: what the terms mean and which classes they belong to
- taxonomy_build.lexical_tree: one tree out of all that
- taxonomy_build.llm_edge_judge: optional second opinion of a language model
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.job_helper import add_job_event, is_job_cancelled, update_job_status, update_taxonomy_status
from app.pipeline.taxonomy_build.build_context import load_build_context
from app.pipeline.taxonomy_build.build_generation import build_pairs
from app.pipeline.taxonomy_build.build_persistence import finalize_empty, finalize_success, persist_taxonomy_edges
from app.pipeline.taxonomy_build.llm_edge_judge import review_edges
from app.pipeline.taxonomy_quality import compute_graph_quality, evaluate_quality_gate


def handle_build(session: Session, msg: dict) -> None:
    """Build taxonomy hierarchy."""
    job_id = str(msg.get("jobId") or msg.get("job_id"))
    collection_id = str(msg.get("collectionId") or msg.get("collection_id"))
    taxonomy_version_id = str(msg.get("taxonomyVersionId") or msg.get("taxonomy_version_id"))
    job_type = str(msg.get("jobType") or msg.get("job_type") or "").strip().upper()
    terminal_build_stage = job_type in {"", "TAXONOMY"}

    update_job_status(session, job_id, "RUNNING", progress=0)
    update_taxonomy_status(session, taxonomy_version_id, "RUNNING")
    add_job_event(session, job_id, "INFO", "Taxonomy build started")

    ctx = load_build_context(session, job_id, collection_id, taxonomy_version_id, msg.get("params", {}))
    if not ctx.concepts:
        finalize_empty(ctx, "No concepts found — skipping build", mark_taxonomy_ready=terminal_build_stage)
        return

    pairs = review_edges(ctx, build_pairs(ctx))
    if is_job_cancelled(session, job_id):  # the models above can take minutes
        return
    if not pairs:
        finalize_empty(ctx, "No taxonomy relations found", mark_taxonomy_ready=terminal_build_stage)
        return

    nodes = {c.canonical for c in ctx.concepts}.union(*((p["hypernym"], p["hyponym"]) for p in pairs))
    report = compute_graph_quality(pairs, len(nodes))
    add_job_event(
        session,
        job_id,
        "INFO",
        "Quality gate metrics: "
        + ", ".join(
            f"{name}={report[name]:.3f}"
            for name in ("edge_density", "largest_component_ratio", "hubness", "lexical_noise_rate")
        ),
    )
    violations = "; ".join(evaluate_quality_gate(report, ctx.settings.quality_thresholds))
    if violations:
        add_job_event(session, job_id, "WARN", f"Quality gate violations: {violations}")
        if ctx.settings.enforce_quality_gate:
            update_taxonomy_status(session, taxonomy_version_id, "FAILED")
            update_job_status(session, job_id, "FAILED", progress=100, error_message=f"Quality gate failed: {violations}")
            return

    add_job_event(session, job_id, "INFO", f"After post-processing: {len(pairs)} edges")
    update_job_status(session, job_id, "RUNNING", progress=80)
    finalize_success(ctx, persist_taxonomy_edges(ctx, pairs), mark_taxonomy_ready=terminal_build_stage)
