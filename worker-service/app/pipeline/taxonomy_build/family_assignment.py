from __future__ import annotations

from app.pipeline.taxonomy_build.concept_families import ConceptFamily
from app.pipeline.taxonomy_build.concept_normalization import ConceptMetadata


def build_family_assignments(
    metadata: dict[str, ConceptMetadata],
    assignments: dict[str, tuple[str, ...]],
    families: dict[str, ConceptFamily],
) -> dict[str, tuple[dict[str, float | str | bool], ...]]:
    out: dict[str, tuple[dict[str, float | str | bool], ...]] = {}
    for label, assigned in assignments.items():
        meta = metadata[label]
        rows: list[dict[str, float | str | bool]] = []
        for rank, family in enumerate(assigned):
            fam = families.get(family)
            if fam is None:
                continue
            score = 0.74
            if meta.head == family:
                score += 0.12
            if family in meta.modifiers:
                score += 0.05
            score += min(0.06, 0.01 * fam.support)
            rows.append(
                {
                    "family": family,
                    "score": round(min(0.95, score), 4),
                    "primary": rank == 0,
                    "root_label": fam.root_label or "",
                }
            )
        out[label] = tuple(rows)
    return out
