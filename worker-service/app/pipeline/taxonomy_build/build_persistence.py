from __future__ import annotations

import uuid

from app.db import Concept, TaxonomyEdge
from app.job_helper import add_job_event, update_job_status, update_taxonomy_status
from app.logger import get_logger
from app.pipeline.taxonomy_build.build_context import BuildContext

log = get_logger(__name__)


def persist_taxonomy_edges(ctx: BuildContext, pairs: list[dict]) -> int:
    """Replaces the edges of this version."""
    ctx.session.query(TaxonomyEdge).filter(TaxonomyEdge.taxonomy_version_id == ctx.taxonomy_version_id).delete()
    concepts = {label: _concept(ctx, label) for pair in pairs for label in (pair["hypernym"], pair["hyponym"])}
    ctx.session.flush()  # new classes first, the edges refer to them
    ctx.session.add_all(
        TaxonomyEdge(
            id=uuid.uuid4(),
            taxonomy_version_id=ctx.taxonomy_version_id,
            parent_concept_id=concepts[pair["hypernym"]].id,
            child_concept_id=concepts[pair["hyponym"]].id,
            relation="is_a",
            score=pair["score"],
            evidence=[pair["evidence"]] if isinstance(pair["evidence"], dict) else pair["evidence"],
        )
        for pair in pairs
    )
    ctx.session.commit()
    return len(pairs)


def _concept(ctx: BuildContext, label: str) -> Concept:
    """A class that is no term of the texts becomes a concept without occurrences; the next build uses it again."""
    if label not in ctx.concept_map:
        ctx.concept_map[label] = Concept(
            id=uuid.uuid4(),
            collection_id=ctx.collection_id,
            canonical=label,
            surface_forms=[label],
            lang=ctx.dominant_lang,
            score=0.0,
        )
        ctx.session.add(ctx.concept_map[label])
    return ctx.concept_map[label]


def finalize_success(ctx: BuildContext, stored: int, *, mark_taxonomy_ready: bool = True) -> None:
    if mark_taxonomy_ready:
        update_taxonomy_status(ctx.session, ctx.taxonomy_version_id, "READY")
    add_job_event(
        ctx.session,
        ctx.job_id,
        "INFO",
        f"Taxonomy build complete: {stored} edges, method={ctx.settings.method}",
    )
    update_job_status(ctx.session, ctx.job_id, "RUNNING", progress=100)
    log.info(
        "Taxonomy build complete: collection=%s version=%s edges=%d",
        ctx.collection_id,
        ctx.taxonomy_version_id,
        stored,
    )


def finalize_empty(ctx: BuildContext, message: str, *, mark_taxonomy_ready: bool = True) -> None:
    add_job_event(ctx.session, ctx.job_id, "WARN", message)
    if mark_taxonomy_ready:
        update_taxonomy_status(ctx.session, ctx.taxonomy_version_id, "READY")
    update_job_status(ctx.session, ctx.job_id, "RUNNING", progress=100)
