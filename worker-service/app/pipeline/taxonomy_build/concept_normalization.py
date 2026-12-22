from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.pipeline.term_extraction_cleaning import concept_quality_flags
from app.pipeline.taxonomy_text import tokenize

CONTROLLED_FAMILY_HEADS = {
    "analysis",
    "attention",
    "classification",
    "clustering",
    "data",
    "dataset",
    "decoder",
    "detection",
    "encoder",
    "energy",
    "estimation",
    "feedback",
    "function",
    "game",
    "generation",
    "instruction",
    "language",
    "learning",
    "medicine",
    "model",
    "modeling",
    "optimization",
    "preference",
    "prediction",
    "prompt",
    "recommendation",
    "reduction",
    "reasoning",
    "regression",
    "robot",
    "robotics",
    "reward",
    "retrieval",
    "security",
    "segmentation",
    "sentence",
    "space",
    "sport",
    "system",
    "task",
    "thought",
    "tool",
    "vision",
}


@dataclass(frozen=True)
class ConceptMetadata:
    label: str
    normalized_label: str
    tokens: tuple[str, ...]
    head: str
    modifiers: tuple[str, ...]
    doc_freq: int
    score: float
    quality_flags: frozenset[str]
    is_generic_anchor: bool
    has_hard_flags: bool


def singularize_token(token: str) -> str:
    token = (token or "").strip().lower()
    if len(token) > 4 and token.endswith("ies"):
        return f"{token[:-3]}y"
    if len(token) > 4 and token.endswith("ses"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def canonical_tokens(label: str) -> tuple[str, ...]:
    return tuple(singularize_token(token) for token in tokenize(label or ""))


def normalize_concept_label(label: str) -> str:
    return " ".join(canonical_tokens(label))


def build_concept_metadata(
    concepts: list[Any],
    concept_doc_freq: dict[str, int],
    concept_scores: dict[str, float],
) -> dict[str, ConceptMetadata]:
    metadata: dict[str, ConceptMetadata] = {}
    for concept in concepts:
        label = str(getattr(concept, "canonical", "") or "").strip()
        if not label:
            continue
        tokens = canonical_tokens(label)
        if not tokens:
            continue
        quality_flags = frozenset(concept_quality_flags(label))
        metadata[label] = ConceptMetadata(
            label=label,
            normalized_label=" ".join(tokens),
            tokens=tokens,
            head=tokens[-1],
            modifiers=tokens[:-1],
            doc_freq=int(concept_doc_freq.get(label, 0) or 0),
            score=float(concept_scores.get(label, 0.0) or 0.0),
            quality_flags=quality_flags,
            is_generic_anchor=("weak_single_anchor" in quality_flags and len(quality_flags - {"weak_single_anchor"}) == 0),
            has_hard_flags=bool(quality_flags - {"weak_single_anchor"}),
        )
    return metadata


def alias_groups(metadata: dict[str, ConceptMetadata]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {}
    for label, meta in metadata.items():
        groups.setdefault(meta.normalized_label, []).append(label)
    return groups
