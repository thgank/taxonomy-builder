from __future__ import annotations

from dataclasses import dataclass

from app.pipeline.taxonomy_build.concept_normalization import (
    CONTROLLED_FAMILY_HEADS,
    ConceptMetadata,
)


@dataclass(frozen=True)
class ConceptFamily:
    name: str
    root_label: str | None
    members: tuple[str, ...]
    support: int
    controlled: bool


def _candidate_families(meta: ConceptMetadata) -> list[str]:
    candidates: list[str] = []
    if meta.head in CONTROLLED_FAMILY_HEADS:
        candidates.append(meta.head)
    for token in meta.modifiers:
        if token in CONTROLLED_FAMILY_HEADS and token not in candidates:
            candidates.append(token)
    return candidates


def infer_concept_families(
    metadata: dict[str, ConceptMetadata],
    *,
    min_family_support: int = 2,
) -> tuple[dict[str, tuple[str, ...]], dict[str, ConceptFamily], dict[str, str | None]]:
    labels = set(metadata)
    family_members: dict[str, list[str]] = {}
    for label, meta in metadata.items():
        if meta.has_hard_flags:
            continue
        for family in _candidate_families(meta):
            family_members.setdefault(family, []).append(label)

    families: dict[str, ConceptFamily] = {}
    family_roots: dict[str, str | None] = {}
    for family, members in family_members.items():
        root_label = family if family in labels else None
        support = len(members)
        if support < min_family_support and root_label is None and family not in CONTROLLED_FAMILY_HEADS:
            continue
        ordered_members = sorted(
            set(members),
            key=lambda label: (
                0 if label == root_label else 1,
                len(metadata[label].tokens),
                -metadata[label].doc_freq,
                -metadata[label].score,
                label,
            ),
        )
        families[family] = ConceptFamily(
            name=family,
            root_label=root_label,
            members=tuple(ordered_members),
            support=support,
            controlled=(family in CONTROLLED_FAMILY_HEADS),
        )
        family_roots[family] = root_label

    assignments: dict[str, tuple[str, ...]] = {}
    for label, meta in metadata.items():
        candidates = [
            family
            for family in _candidate_families(meta)
            if family in families
        ]
        ordered = sorted(
            candidates,
            key=lambda family: (
                0 if meta.head == family else 1,
                0 if family_roots.get(family) == family else 1,
                -families[family].support,
                family,
            ),
        )
        assignments[label] = tuple(ordered)

    return assignments, families, family_roots
