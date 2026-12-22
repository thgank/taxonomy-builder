from types import SimpleNamespace

from app.pipeline.taxonomy_build.quality_objective import candidate_from_pool_item
from app.pipeline.taxonomy_build.specific_parent_promotion import promote_specific_parents


def _ctx():
    return SimpleNamespace(
        settings=SimpleNamespace(
            stage_c_specific_parent_promotion_enabled=True,
            stage_c_min_edge_score=0.58,
            stage_c_min_ranker_score=0.60,
        ),
        concept_labels=["model", "palm", "palm model"],
        family_map={
            "model": ("model",),
            "palm": ("model", "palm"),
            "palm model": ("model", "palm"),
        },
        primary_family_by_concept={
            "model": "model",
            "palm": "palm",
            "palm model": "palm",
        },
        backbone_roots=("model",),
    )


def test_specific_parent_promotion_replaces_generic_direct_parent_when_connected():
    edges = [
        {"hypernym": "model", "hyponym": "palm", "score": 0.92, "evidence": {"method": "backbone_root"}},
        {"hypernym": "model", "hyponym": "palm model", "score": 0.95, "evidence": {"method": "backbone_root"}},
    ]
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "palm",
                "hyponym": "palm model",
                "score": 0.91,
                "evidence": {"method": "component_bridge"},
            },
            "method": "component_bridge",
            "feature_vector": {
                "ranker_score": 0.94,
                "semantic_similarity": 0.84,
                "lexical_similarity": 0.61,
                "child_contains_parent_tokens": 1.0,
            },
        }
    )

    promoted, stats = promote_specific_parents(_ctx(), edges, [candidate])

    keys = {(edge["hypernym"], edge["hyponym"]) for edge in promoted}
    assert ("palm", "palm model") in keys
    assert ("model", "palm model") not in keys
    assert stats["promoted"] == 1
    assert promoted[1]["evidence"]["stage_c_promotion"]["old_parent"] == "model"


def test_specific_parent_promotion_keeps_generic_when_replacement_disconnects():
    ctx = _ctx()
    ctx.concept_labels = ["model", "palm", "palm model", "source models"]
    edges = [
        {"hypernym": "model", "hyponym": "palm model", "score": 0.95, "evidence": {"method": "backbone_root"}},
        {"hypernym": "model", "hyponym": "source models", "score": 0.90, "evidence": {"method": "backbone_root"}},
    ]
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "palm",
                "hyponym": "palm model",
                "score": 0.91,
                "evidence": {"method": "component_bridge"},
            },
            "method": "component_bridge",
            "feature_vector": {
                "ranker_score": 0.94,
                "semantic_similarity": 0.84,
                "lexical_similarity": 0.61,
                "child_contains_parent_tokens": 1.0,
            },
        }
    )

    promoted, stats = promote_specific_parents(ctx, edges, [candidate])

    assert promoted == edges
    assert stats["promoted"] == 0


def test_specific_parent_promotion_protects_llm_accepted_generic_edge():
    edges = [
        {
            "hypernym": "model",
            "hyponym": "palm",
            "score": 0.92,
            "evidence": {"method": "backbone_root"},
        },
        {
            "hypernym": "model",
            "hyponym": "palm model",
            "score": 0.95,
            "evidence": {"method": "backbone_root", "llm": {"decision": "accept"}},
        },
    ]
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "palm",
                "hyponym": "palm model",
                "score": 0.91,
                "evidence": {"method": "component_bridge"},
            },
            "method": "component_bridge",
            "feature_vector": {
                "ranker_score": 0.94,
                "semantic_similarity": 0.84,
                "lexical_similarity": 0.61,
                "child_contains_parent_tokens": 1.0,
            },
        }
    )

    promoted, stats = promote_specific_parents(_ctx(), edges, [candidate])

    assert promoted == edges
    assert stats["promoted"] == 0
