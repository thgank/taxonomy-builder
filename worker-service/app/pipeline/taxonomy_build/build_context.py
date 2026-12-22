from __future__ import annotations

from collections import defaultdict

from sqlalchemy.orm import Session

from app.config import REPO_ROOT, config
from app.db import (
    Concept,
    ConceptOccurrence,
    DocumentChunk,
    TaxonomyThresholdProfile,
)
from app.job_helper import add_job_event
from app.pipeline.taxonomy_build.build_types import BuildContext
from app.pipeline.taxonomy_build.concept_families import infer_concept_families
from app.pipeline.taxonomy_build.concept_normalization import alias_groups, build_concept_metadata
from app.pipeline.taxonomy_build.backbone_induction import induce_backbone
from app.pipeline.taxonomy_build.family_assignment import build_family_assignments
from app.pipeline.taxonomy_build.hypernym_ranker_loader import load_hypernym_ranker
from app.pipeline.taxonomy_build.pair_ops import compute_pair_cooccurrence
from app.pipeline.taxonomy_build_settings import load_build_settings
from app.pipeline.term_extraction import load_chunks_by_lang


def _load_threshold_profile(session: Session, collection_id: str, profile_name: str) -> tuple[str | None, dict]:
    collection_profile = (
        session.query(TaxonomyThresholdProfile)
        .filter(
            TaxonomyThresholdProfile.collection_id == collection_id,
            TaxonomyThresholdProfile.is_active.is_(True),
            TaxonomyThresholdProfile.name == profile_name,
        )
        .order_by(TaxonomyThresholdProfile.created_at.desc())
        .first()
    )
    if collection_profile:
        return str(collection_profile.id), dict(collection_profile.profile or {})
    if not config.threshold_profile_global_fallback:
        return None, {}
    global_profile = (
        session.query(TaxonomyThresholdProfile)
        .filter(
            TaxonomyThresholdProfile.collection_id.is_(None),
            TaxonomyThresholdProfile.is_active.is_(True),
            TaxonomyThresholdProfile.name == profile_name,
        )
        .order_by(TaxonomyThresholdProfile.created_at.desc())
        .first()
    )
    if not global_profile:
        return None, {}
    return str(global_profile.id), dict(global_profile.profile or {})


def _load_edge_ranker(model_path: str) -> object | None:
    path = REPO_ROOT / model_path
    if not path.exists():
        return None
    try:
        import joblib
        return joblib.load(path)
    except Exception:
        return None


def _build_evidence_index(
    session: Session,
    concepts: list[Concept],
    max_per_concept: int,
) -> dict[str, list[dict]]:
    if not concepts:
        return {}
    concept_ids = [c.id for c in concepts]
    rows = (
        session.query(ConceptOccurrence, DocumentChunk)
        .join(DocumentChunk, ConceptOccurrence.chunk_id == DocumentChunk.id)
        .filter(ConceptOccurrence.concept_id.in_(concept_ids))
        .all()
    )
    concept_by_id = {str(c.id): c for c in concepts}
    out: dict[str, list[dict]] = defaultdict(list)
    for occ, chunk in rows:
        concept = concept_by_id.get(str(occ.concept_id))
        if not concept:
            continue
        items = out[concept.canonical]
        if len(items) >= max_per_concept:
            continue
        snippet = (occ.snippet or chunk.text or "").strip()
        if not snippet:
            continue
        items.append(
            {
                "snippet": snippet[:600],
                "lang": (chunk.lang or concept.lang or config.default_language or "en").lower()[:2],
                "document_id": str(chunk.document_id),
                "confidence": float(occ.confidence or 0.0),
            }
        )
    return dict(out)


def _load_mentions(session: Session, concepts: list[Concept]) -> tuple[dict[str, int], dict[tuple[str, str], float]]:
    """Document frequency of every concept and how often two of them share a chunk."""
    labels = {c.id: c.canonical for c in concepts}
    rows = (
        session.query(ConceptOccurrence.concept_id, ConceptOccurrence.chunk_id, DocumentChunk.document_id)
        .join(DocumentChunk, ConceptOccurrence.chunk_id == DocumentChunk.id)
        .filter(ConceptOccurrence.concept_id.in_(list(labels)))
        .all()
    )
    documents: dict[str, set] = {label: set() for label in labels.values()}
    in_chunk: dict[object, set[str]] = defaultdict(set)
    for concept_id, chunk_id, document_id in rows:
        documents[labels[concept_id]].add(document_id)
        in_chunk[chunk_id].add(labels[concept_id])
    return {label: len(found) for label, found in documents.items()}, compute_pair_cooccurrence(in_chunk.values())


def load_build_context(
    session: Session,
    job_id: str,
    collection_id: str,
    taxonomy_version_id: str,
    params: dict,
) -> BuildContext:
    concepts = (
        session.query(Concept)
        .filter(Concept.collection_id == collection_id)
        .order_by(Concept.score.desc(), Concept.canonical)
        .all()
    )
    settings = load_build_settings(params, len(concepts))
    concept_map = {c.canonical: c for c in concepts}
    concept_doc_freq, cooccurrence = _load_mentions(session, concepts)
    concept_scores = {c.canonical: float(c.score or 0.0) for c in concepts}
    concept_metadata = build_concept_metadata(concepts, concept_doc_freq, concept_scores)
    normalized_alias_groups = alias_groups(concept_metadata)
    family_map, families, family_roots = infer_concept_families(concept_metadata)
    family_assignments = build_family_assignments(concept_metadata, family_map, families)
    backbone = induce_backbone(concept_metadata, family_map, families, family_roots)

    lang_groups = load_chunks_by_lang(session, collection_id)
    lang_counts = {lang: len(chunks) for lang, chunks in lang_groups.items()}
    dominant_lang = max(lang_counts, key=lang_counts.get) if lang_counts else "en"
    threshold_profile_id, threshold_profile = _load_threshold_profile(
        session,
        collection_id,
        settings.threshold_profile_name,
    )
    ranker = None
    if settings.enable_hypernym_ranker:
        ranker = load_hypernym_ranker(settings.hypernym_ranker_model_path)
    if ranker is None and settings.edge_ranker_enabled:
        ranker = _load_edge_ranker(settings.edge_ranker_model_path)
    if ranker is None and (settings.enable_hypernym_ranker or settings.edge_ranker_enabled):
        add_job_event(session, job_id, "WARN", "A ranker is enabled, but its model could not be loaded: edges are not ranked")
    evidence_index: dict[str, list[dict]] = {}
    if settings.evidence_linking_enabled:
        evidence_index = _build_evidence_index(
            session,
            concepts,
            max_per_concept=max(1, settings.evidence_top_k),
        )

    return BuildContext(
        session=session,
        job_id=job_id,
        collection_id=collection_id,
        taxonomy_version_id=taxonomy_version_id,
        params=params,
        settings=settings,
        concepts=concepts,
        concept_map=concept_map,
        concept_doc_freq=concept_doc_freq,
        concept_scores=concept_scores,
        lang_groups=lang_groups,
        lang_counts=lang_counts,
        dominant_lang=dominant_lang,
        concept_labels=[c.canonical for c in concepts],
        method=settings.method,
        threshold_profile_id=threshold_profile_id,
        threshold_profile=threshold_profile,
        ranker=ranker,
        evidence_index=evidence_index,
        concept_metadata=concept_metadata,
        alias_groups=normalized_alias_groups,
        family_map=family_map,
        family_assignments=family_assignments,
        family_roots=backbone.family_roots,
        backbone_roots=backbone.roots,
        primary_family_by_concept=backbone.primary_family_by_concept,
        cooccurrence=cooccurrence,
    )
