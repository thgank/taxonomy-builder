from types import SimpleNamespace
import uuid

from app.pipeline.taxonomy_build.synthetic_parent_induction import apply_synthetic_parent_induction


class _Session:
    def __init__(self):
        self.added = []
        self.flush_count = 0

    def add(self, item):
        self.added.append(item)

    def flush(self):
        self.flush_count += 1


def _concept(label: str, score: float = 0.75):
    return SimpleNamespace(
        id=uuid.uuid4(),
        collection_id=uuid.uuid4(),
        canonical=label,
        surface_forms=[label],
        lang="en",
        score=score,
    )


def _ctx(labels, *, enabled=True, global_root_enabled=False, scores=None, doc_freq=None):
    scores = scores or {}
    doc_freq = doc_freq or {}
    concepts = [_concept(label, scores.get(label, 0.75)) for label in labels]
    return SimpleNamespace(
        session=_Session(),
        collection_id=uuid.uuid4(),
        dominant_lang="en",
        concepts=concepts,
        concept_map={concept.canonical: concept for concept in concepts},
        concept_labels=[concept.canonical for concept in concepts],
        concept_doc_freq={concept.canonical: doc_freq.get(concept.canonical, 3) for concept in concepts},
        concept_scores={concept.canonical: float(concept.score) for concept in concepts},
        primary_family_by_concept={concept.canonical: None for concept in concepts},
        settings=SimpleNamespace(
            synthetic_parent_induction_enabled=enabled,
            synthetic_parent_min_children=2,
            synthetic_parent_max_parents=4,
            synthetic_parent_max_children_per_parent=4,
            synthetic_parent_min_child_score=0.40,
            synthetic_parent_docfreq_score_floor=0.32,
            synthetic_parent_docfreq_min_child_df=5,
            synthetic_parent_global_root_enabled=global_root_enabled,
            synthetic_parent_global_root_label="machine learning concept",
            synthetic_parent_attach_existing_roots=True,
            synthetic_parent_max_existing_roots=4,
        ),
    )


def test_synthetic_parent_induction_creates_parent_concepts_and_edges():
    ctx = _ctx(
        [
            "model",
            "palm model",
            "arithmetic reasoning",
            "word problem",
            "big bench",
            "trivia qa",
        ]
    )
    state = SimpleNamespace(
        unique_pairs=[
            {
                "hypernym": "model",
                "hyponym": "palm model",
                "score": 1.0,
                "evidence": {"method": "baseline"},
            }
        ],
        candidate_logs=[],
    )

    stats = apply_synthetic_parent_induction(ctx, state)

    assert stats["enabled"] is True
    assert stats["created_parents"] == 2
    assert stats["added_edges"] == 4
    assert "reasoning task" in ctx.concept_map
    assert "evaluation benchmark" in ctx.concept_map
    assert ctx.session.flush_count == 2
    assert ("reasoning task", "arithmetic reasoning") in {
        (edge["hypernym"], edge["hyponym"]) for edge in state.unique_pairs
    }
    assert ("evaluation benchmark", "big bench") in {
        (edge["hypernym"], edge["hyponym"]) for edge in state.unique_pairs
    }
    assert all(log["method"] == "synthetic_parent_induction" for log in state.candidate_logs)


def test_synthetic_parent_induction_adds_global_root_backbone():
    ctx = _ctx(
        [
            "model",
            "palm model",
            "arithmetic reasoning",
            "word problem",
            "big bench",
            "trivia qa",
        ],
        global_root_enabled=True,
    )
    state = SimpleNamespace(
        unique_pairs=[
            {
                "hypernym": "model",
                "hyponym": "palm model",
                "score": 1.0,
                "evidence": {"method": "baseline"},
            }
        ],
        candidate_logs=[],
    )

    stats = apply_synthetic_parent_induction(ctx, state)
    edges = {(edge["hypernym"], edge["hyponym"]) for edge in state.unique_pairs}

    assert stats["created_parents"] == 3
    assert stats["added_edges"] == 7
    assert stats["global_root_created"] is True
    assert stats["global_root_edges"] == 3
    assert "machine learning concept" in ctx.concept_map
    assert ("machine learning concept", "reasoning task") in edges
    assert ("machine learning concept", "evaluation benchmark") in edges
    assert ("machine learning concept", "model") in edges
    assert ctx.session.flush_count == 3
    assert any(log["method"] == "synthetic_global_root" for log in state.candidate_logs)


def test_synthetic_parent_induction_allows_low_score_children_with_docfreq_support():
    ctx = _ctx(
        ["arithmetic reasoning", "word problem", "symbol mapping", "binomial coefficient"],
        scores={
            "arithmetic reasoning": 0.38,
            "word problem": 0.34,
            "symbol mapping": 0.36,
            "binomial coefficient": 0.35,
        },
        doc_freq={
            "arithmetic reasoning": 16,
            "word problem": 17,
            "symbol mapping": 8,
            "binomial coefficient": 1,
        },
    )
    state = SimpleNamespace(unique_pairs=[], candidate_logs=[])

    stats = apply_synthetic_parent_induction(ctx, state)
    edges = {(edge["hypernym"], edge["hyponym"]) for edge in state.unique_pairs}

    assert stats["created_parents"] == 1
    assert stats["added_edges"] == 3
    assert ("reasoning task", "arithmetic reasoning") in edges
    assert ("reasoning task", "word problem") in edges
    assert ("reasoning task", "symbol mapping") in edges
    assert ("reasoning task", "binomial coefficient") not in edges


def test_synthetic_parent_induction_skips_noise_and_small_clusters():
    ctx = _ctx(["coin still", "url https", "llama"])
    state = SimpleNamespace(unique_pairs=[], candidate_logs=[])

    stats = apply_synthetic_parent_induction(ctx, state)

    assert stats["added_edges"] == 0
    assert ctx.session.added == []
    assert state.unique_pairs == []


def test_synthetic_parent_induction_disabled_is_noop():
    ctx = _ctx(["arithmetic reasoning", "word problem"], enabled=False)
    state = SimpleNamespace(unique_pairs=[], candidate_logs=[])

    stats = apply_synthetic_parent_induction(ctx, state)

    assert stats == {"enabled": False, "added_edges": 0, "created_parents": 0}
    assert state.unique_pairs == []


def test_zero_means_zero():
    labels = ["arithmetic reasoning", "commonsense reasoning", "word problem"]
    ctx = _ctx(labels, scores=dict.fromkeys(labels, 0.1))
    ctx.settings.synthetic_parent_min_child_score = 0
    state = SimpleNamespace(unique_pairs=[], candidate_logs=[])

    ctx.settings.synthetic_parent_max_parents = 0
    assert apply_synthetic_parent_induction(ctx, state)["created_parents"] == 0
    ctx.settings.synthetic_parent_max_parents = 4
    assert apply_synthetic_parent_induction(ctx, state)["created_parents"] > 0
