from __future__ import annotations

from app.pipeline.taxonomy_build.backbone_types import BackbonePlan
from app.pipeline.taxonomy_build.concept_families import ConceptFamily
from app.pipeline.taxonomy_build.concept_normalization import ConceptMetadata


def induce_backbone(
    metadata: dict[str, ConceptMetadata],
    assignments: dict[str, tuple[str, ...]],
    families: dict[str, ConceptFamily],
    family_roots: dict[str, str | None],
) -> BackbonePlan:
    primary_family_by_concept: dict[str, str | None] = {
        label: (assigned[0] if assigned else None)
        for label, assigned in assignments.items()
    }
    roots = tuple(
        sorted(
            {
                root
                for root in family_roots.values()
                if root and root in metadata and not metadata[root].has_hard_flags
            },
            key=lambda label: (
                len(metadata[label].tokens),
                -metadata[label].doc_freq,
                label,
            ),
        )
    )

    root_edges: list[dict] = []
    root_set = set(roots)
    for child, family in primary_family_by_concept.items():
        if not family:
            continue
        child_meta = metadata.get(child)
        if child_meta is None or child_meta.has_hard_flags or len(child_meta.tokens) < 2:
            continue
        parent = family_roots.get(family)
        if not parent or parent == child or parent not in root_set:
            continue
        root_edges.append(
            {
                "hypernym": parent,
                "hyponym": child,
                "score": 0.78,
                "evidence": {
                    "method": "backbone_root",
                    "family": family,
                    "lexical_similarity": round(1.0 / max(1, len(set(child_meta.tokens))), 4),
                    "similarity": 0.78,
                },
            }
        )

    return BackbonePlan(
        roots=roots,
        family_roots=dict(family_roots),
        primary_family_by_concept=primary_family_by_concept,
        root_edges=tuple(root_edges),
    )
