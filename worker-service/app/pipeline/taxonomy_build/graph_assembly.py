from __future__ import annotations

from app.pipeline.taxonomy_build.assembly_constraints import (
    backbone_seed_priority,
    family_compatibility_score,
)
from app.pipeline.taxonomy_build.graph_metrics import edge_key


def select_backbone_seed_edges(ctx, pool: list[dict], baseline: list[dict]) -> list[dict]:
    baseline_keys = {edge_key(edge) for edge in baseline}
    candidates = [
        item["edge"]
        for item in pool
        if edge_key(item["edge"]) not in baseline_keys
        and backbone_seed_priority(ctx, item["edge"]) >= 0.18
    ]
    candidates.sort(
        key=lambda edge: (
            backbone_seed_priority(ctx, edge),
            float(edge.get("score", 0.0) or 0.0),
        ),
        reverse=True,
    )
    max_seeds = max(0, min(8, len(getattr(ctx, "backbone_roots", ()))))
    return candidates[:max_seeds]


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
    utility += 0.08 * family_compatibility_score(ctx, parent, child)
    utility += backbone_seed_priority(ctx, edge)
    utility -= 0.02 * max(0, parent_degree - 4)
    if cross_component and parent in set(getattr(ctx, "backbone_roots", ())):
        utility += 0.06
    return utility
