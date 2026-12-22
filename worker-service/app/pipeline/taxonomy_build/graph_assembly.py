from __future__ import annotations

from app.pipeline.taxonomy_build.assembly_constraints import family_compatibility_score


def assembly_utility(
    ctx,
    edge: dict,
    *,
    base_utility: float,
    cross_component: bool,
    parent_degree: int,
) -> float:
    parent = str(edge.get("hypernym", "") or "")
    child = str(edge.get("hyponym", "") or "")
    utility = float(base_utility)
    utility += 0.16 * family_compatibility_score(ctx, parent, child)
    utility -= 0.02 * max(0, parent_degree - 4)
    if cross_component and parent in set(getattr(ctx, "backbone_roots", ())):
        utility += 0.06
    return utility
