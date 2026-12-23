"""What a taxonomy is built from: the terms of a collection, their mentions, and the settings of the job."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.config import config
from app.db import Concept, ConceptOccurrence, DocumentChunk
from app.pipeline.lexicon import LANGUAGES
from app.pipeline.term_extraction import load_chunks_by_lang

Mention = tuple[uuid.UUID, int, int]  # chunk, start and end offset
CONTEXT_CHARS = 120  # shown on each side of a mention


@dataclass(frozen=True)
class BuildSettings:
    method: str  # "hearst" uses only what the texts say, any other method builds a tree with the lexicon
    max_depth: int
    quality_thresholds: dict[str, float]
    enforce_quality_gate: bool
    llm_edge_judge_enabled: bool
    llm_max_candidates_per_job: int
    llm_reject_confidence: float
    llm_prompt_evidence_top_k: int


@dataclass
class BuildContext:
    session: Session
    job_id: str
    collection_id: str
    taxonomy_version_id: str
    settings: BuildSettings
    concepts: list[Concept]  # the terms, the best first
    concept_map: dict[str, Concept]  # by label; also holds the classes that earlier builds have added
    mentions: dict[str, list[Mention]]  # of every term, in the order of the documents
    lang_groups: dict[str, list[DocumentChunk]]
    dominant_lang: str


def load_build_settings(params: dict) -> BuildSettings:
    def value(name: str):
        return params.get(name, getattr(config, name))

    return BuildSettings(
        method=params.get("method_taxonomy", "hybrid"),
        max_depth=int(value("max_depth")),
        quality_thresholds={
            name: float(value(f"quality_{name}"))
            for name in ("min_edge_density", "min_largest_component_ratio", "max_hubness", "max_lexical_noise_rate")
        },
        enforce_quality_gate=bool(params.get("enforce_quality_gate", False)),
        llm_edge_judge_enabled=bool(value("llm_edge_judge_enabled")),
        llm_max_candidates_per_job=int(value("llm_max_candidates_per_job")),
        llm_reject_confidence=float(value("llm_reject_confidence")),
        llm_prompt_evidence_top_k=int(value("llm_prompt_evidence_top_k")),
    )


def load_build_context(
    session: Session, job_id: str, collection_id: str, taxonomy_version_id: str, params: dict
) -> BuildContext:
    concepts = (
        session.query(Concept)
        .filter(Concept.collection_id == collection_id)
        .order_by(Concept.score.desc(), Concept.canonical)
        .all()
    )
    lang_groups = load_chunks_by_lang(session, collection_id)
    mentions = _load_mentions(session, concepts, lang_groups)
    counts = {lang: len(chunks) for lang, chunks in lang_groups.items() if lang in LANGUAGES}
    return BuildContext(
        session=session,
        job_id=job_id,
        collection_id=collection_id,
        taxonomy_version_id=taxonomy_version_id,
        settings=load_build_settings(params),
        concepts=[c for c in concepts if c.canonical in mentions],  # a class added by a build is not mentioned
        concept_map={c.canonical: c for c in concepts},
        mentions=mentions,
        lang_groups=lang_groups,
        dominant_lang=max(counts, key=counts.get, default="en"),
    )


def _load_mentions(
    session: Session, concepts: list[Concept], lang_groups: dict[str, list[DocumentChunk]]
) -> dict[str, list[Mention]]:
    labels = {c.id: c.canonical for c in concepts}
    position = {chunk.id: i for i, chunk in enumerate(c for chunks in lang_groups.values() for c in chunks)}
    rows = (
        session.query(
            ConceptOccurrence.concept_id,
            ConceptOccurrence.chunk_id,
            ConceptOccurrence.start_offset,
            ConceptOccurrence.end_offset,
        )
        .filter(ConceptOccurrence.concept_id.in_(list(labels)))
        .all()
    )
    mentions: dict[str, list[Mention]] = {}
    for concept, chunk, start, end in sorted((r for r in rows if r[1] in position), key=lambda r: (position[r[1]], r[2])):
        mentions.setdefault(labels[concept], []).append((chunk, start, end))
    return mentions
