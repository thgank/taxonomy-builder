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

    return BackbonePlan(
        roots=roots,
        family_roots=dict(family_roots),
        primary_family_by_concept=primary_family_by_concept,
    )
