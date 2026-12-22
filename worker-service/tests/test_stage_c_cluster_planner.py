from types import SimpleNamespace

from app.pipeline.taxonomy_build.cluster_planner import annotate_candidate_clusters, trim_cluster_pools
from app.pipeline.taxonomy_build.quality_objective import candidate_from_pool_item


def _candidate(parent, child, score=0.8, ranker=0.7):
    return candidate_from_pool_item(
        {
            "edge": {
                "hypernym": parent,
                "hyponym": child,
                "score": score,
                "evidence": {"method": "hearst"},
            },
            "feature_vector": {"ranker_score": ranker},
        }
    )


def test_cluster_planner_routes_candidates_by_primary_child_family():
    ctx = SimpleNamespace(
        family_map={
            "model": ("model",),
            "palm": ("model", "palm"),
            "palm model": ("model", "palm"),
            "pretraining data": ("data",),
        },
        primary_family_by_concept={
            "model": "model",
            "palm": "palm",
            "palm model": "palm",
            "pretraining data": "data",
        },
        settings=SimpleNamespace(stage_c_max_candidate_pool=10),
    )
    candidates = [
        _candidate("palm", "palm model", 0.91, 0.94),
        _candidate("model", "palm model", 0.95, 0.80),
        _candidate("model", "pretraining data", 0.70, 0.65),
    ]

    pools = annotate_candidate_clusters(ctx, candidates)
    trimmed = trim_cluster_pools(ctx, pools)

    assert set(pools) == {"palm", "data"}
    assert candidates[0].feature_vector["stage_c_cluster"] == "palm"
    assert candidates[0].feature_vector["stage_c_family_overlap"] == 2.0
    assert len(trimmed) == 3

