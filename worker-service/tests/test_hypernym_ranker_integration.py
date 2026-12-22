from types import SimpleNamespace
import uuid

from app.pipeline.taxonomy_build import build_generation
from app.pipeline.taxonomy_build.concept_normalization import build_concept_metadata


def _concept(label, lang="en"):
    return SimpleNamespace(id=uuid.uuid4(), canonical=label, lang=lang, score=0.8)


def _ctx():
    concepts = [_concept("model"), _concept("palm model"), _concept("reward model")]
    concept_map = {concept.canonical: concept for concept in concepts}
    return SimpleNamespace(
        settings=SimpleNamespace(
            enable_hypernym_ranker=True,
            hypernym_ranker_min_score=0.6,
            hypernym_ranker_top_k=1,
            hypernym_ranker_require_family_compatibility=True,
            edge_ranker_blend_alpha=0.45,
        ),
        concept_map=concept_map,
        ranker=SimpleNamespace(
            score=lambda *, child, parent, features: {
                ("palm model", "model"): 0.92,
                ("palm model", "reward model"): 0.35,
            }.get((child, parent), 0.0)
        ),
        concept_metadata=build_concept_metadata(
            concepts,
            {"model": 6, "palm model": 3, "reward model": 3},
            {concept.canonical: concept.score for concept in concepts},
        ),
        family_map={
            "model": ("model",),
            "palm model": ("model",),
            "reward model": ("model",),
        },
        primary_family_by_concept={"model": "model", "palm model": "model", "reward model": "model"},
        family_roots={"model": "model"},
        backbone_roots=("model",),
    )


def test_predict_ranker_score_prefers_runtime_hypernym_ranker():
    ctx = _ctx()

    score = build_generation.predict_ranker_score(
        ctx,
        {
            "parent_label": "model",
            "child_label": "palm model",
            "family_overlap_count": 1.0,
            "cross_family": 0.0,
            "backbone_bridge": 0.0,
        },
    )

    assert score == 0.92


def test_saved_edge_ranker_gets_the_features_it_was_trained_on():
    rows = []
    model = SimpleNamespace(predict_proba=lambda batch: rows.extend(batch) or [[0.3, 0.7]])
    ctx = _ctx()
    ctx.settings.enable_hypernym_ranker = False
    ctx.ranker = {"model": model, "feature_name_": ["semantic_similarity", "lexical_similarity"]}
    features = {"parent_label": "model", "child_label": "palm model", "semantic_similarity": 0.8, "lexical_similarity": 0.5, "other": 1.0}

    assert build_generation.predict_ranker_score(ctx, features) == 0.7
    assert rows == [[0.8, 0.5]]


def test_prune_ranked_candidates_per_child_keeps_top_k():
    ctx = _ctx()
    scored_candidates = [
        {
            "edge": {"hypernym": "model", "hyponym": "palm model", "score": 0.9},
            "ranker_score": 0.92,
            "final_score": 0.88,
        },
        {
            "edge": {"hypernym": "reward model", "hyponym": "palm model", "score": 0.8},
            "ranker_score": 0.35,
            "final_score": 0.51,
        },
    ]

    kept = build_generation._prune_ranked_candidates_per_child(ctx, scored_candidates)

    assert len(kept) == 1
    assert kept[0]["edge"]["hypernym"] == "model"
