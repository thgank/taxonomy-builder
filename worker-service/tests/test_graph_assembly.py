from types import SimpleNamespace

from app.pipeline.taxonomy_build.graph_assembly import (
    assembly_utility,
    select_backbone_seed_edges,
)
from app.pipeline.taxonomy_build.assembly_constraints import allow_cross_family_edge


def test_graph_assembly_prefers_backbone_seed_edges():
    ctx = SimpleNamespace(
        family_map={"model": ("model",), "palm model": ("model",)},
        family_roots={"model": "model"},
        backbone_roots=("model",),
    )
    pool = [
        {
            "edge": {"hypernym": "model", "hyponym": "palm model", "score": 0.78, "evidence": {"method": "family_backbone"}},
            "method": "family_backbone",
        },
        {
            "edge": {"hypernym": "other", "hyponym": "palm model", "score": 0.9, "evidence": {"method": "embedding_clustering"}},
            "method": "embedding_clustering",
        },
    ]

    seeds = select_backbone_seed_edges(ctx, pool, baseline=[])
    utility = assembly_utility(
        ctx,
        pool[0]["edge"],
        base_utility=0.78,
        cross_component=True,
        parent_degree=0,
    )

    assert seeds and seeds[0]["hypernym"] == "model"
    assert utility > 0.9


def test_cross_family_gate_allows_strong_lexical_repair_bridge():
    ctx = SimpleNamespace(
        family_map={"model": ("model",), "palm model": ("model",)},
        family_roots={"model": "model"},
        backbone_roots=("model",),
    )

    assert allow_cross_family_edge(
        ctx,
        "palm",
        "palm model",
        method="component_bridge",
        score=0.94,
        ranker_score=0.99,
        features={
            "child_contains_parent_tokens": 1.0,
            "lexical_similarity": 0.60,
            "semantic_similarity": 0.84,
        },
    )

    assert not allow_cross_family_edge(
        ctx,
        "source models",
        "augmented generation",
        method="component_anchor_bridge",
        score=0.77,
        ranker_score=0.84,
        features={
            "child_contains_parent_tokens": 0.0,
            "lexical_similarity": 0.0,
            "semantic_similarity": 0.31,
        },
    )
