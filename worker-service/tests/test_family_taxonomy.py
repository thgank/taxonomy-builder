from types import SimpleNamespace

from app.pipeline.taxonomy_build.family_taxonomy import filter_family_compatible_edges


def test_embedding_edges_survive_when_family_map_is_sparse_but_similarity_is_strong():
    ctx = SimpleNamespace(family_map={}, primary_family_by_concept={}, family_roots={}, backbone_roots=())
    edges = [
        {
            "hypernym": "robotic manipulation",
            "hyponym": "mobile manipulation",
            "score": 0.72,
            "evidence": {"method": "embedding_clustering", "cosine_similarity": 0.72},
        }
    ]

    assert filter_family_compatible_edges(ctx, edges) == edges


def test_embedding_edges_without_family_support_still_need_semantic_or_lexical_support():
    ctx = SimpleNamespace(family_map={"finance": ("finance",)}, primary_family_by_concept={}, family_roots={}, backbone_roots=())
    edges = [
        {
            "hypernym": "finance",
            "hyponym": "mars rover",
            "score": 0.42,
            "evidence": {"method": "embedding_clustering", "cosine_similarity": 0.42},
        }
    ]

    assert filter_family_compatible_edges(ctx, edges) == []
