from app.pipeline.taxonomy_build.hypernym_scorer import score_hypernym_candidate


def test_hypernym_scorer_rewards_family_consistency_and_penalizes_semantic_only():
    boosted = score_hypernym_candidate(
        method="family_backbone",
        base_score=0.62,
        features={
            "family_overlap_count": 1.0,
            "child_contains_parent_tokens": 1.0,
            "parent_contains_child_tokens": 0.0,
            "child_primary_family_root_match": 1.0,
            "parent_is_family_root": 1.0,
            "backbone_bridge": 1.0,
            "cross_family": 0.0,
            "semantic_only_risk": 0.0,
            "same_head": 1.0,
        },
    )
    penalized = score_hypernym_candidate(
        method="embedding_clustering",
        base_score=0.72,
        features={
            "family_overlap_count": 0.0,
            "child_contains_parent_tokens": 0.0,
            "parent_contains_child_tokens": 0.0,
            "child_primary_family_root_match": 0.0,
            "parent_is_family_root": 0.0,
            "backbone_bridge": 0.0,
            "cross_family": 1.0,
            "semantic_only_risk": 1.0,
            "same_head": 0.0,
        },
    )

    assert boosted > 0.72
    assert penalized < 0.60
