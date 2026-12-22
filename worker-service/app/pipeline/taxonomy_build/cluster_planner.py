from __future__ import annotations

from collections import defaultdict

from app.pipeline.taxonomy_build.stage_c_types import StageCCandidate


def annotate_candidate_clusters(ctx, candidates: list[StageCCandidate]) -> dict[str, list[StageCCandidate]]:
    pools: dict[str, list[StageCCandidate]] = defaultdict(list)
    family_map = getattr(ctx, "family_map", {}) or {}
    primary = getattr(ctx, "primary_family_by_concept", {}) or {}
    for candidate in candidates:
        child_family = primary.get(candidate.child)
        parent_family = primary.get(candidate.parent)
        overlap = set(family_map.get(candidate.parent, ())) & set(family_map.get(candidate.child, ()))
        cluster = child_family or parent_family or (sorted(overlap)[0] if overlap else "unassigned")
        candidate.feature_vector["stage_c_cluster"] = cluster
        candidate.feature_vector["stage_c_parent_family"] = parent_family or ""
        candidate.feature_vector["stage_c_child_family"] = child_family or ""
        candidate.feature_vector["stage_c_family_overlap"] = float(len(overlap))
        pools[cluster].append(candidate)
    return dict(pools)


def trim_cluster_pools(ctx, pools: dict[str, list[StageCCandidate]]) -> list[StageCCandidate]:
    max_pool = int(getattr(ctx.settings, "stage_c_max_candidate_pool", 500) or 500)
    per_child: dict[tuple[str, str], int] = defaultdict(int)
    out: list[StageCCandidate] = []
    for cluster, candidates in sorted(pools.items(), key=lambda item: item[0]):
        ranked = sorted(
            candidates,
            key=lambda c: (
                float(c.feature_vector.get("ranker_score", 0.0) or 0.0),
                c.score,
                float(c.feature_vector.get("stage_c_family_overlap", 0.0) or 0.0),
            ),
            reverse=True,
        )
        for candidate in ranked:
            key = (cluster, candidate.child)
            if per_child[key] >= 6:
                continue
            out.append(candidate)
            per_child[key] += 1
            if len(out) >= max_pool:
                return out
    return out

