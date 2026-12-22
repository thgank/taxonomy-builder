from types import SimpleNamespace

import pytest

from app.pipeline.taxonomy_build.graph_assembly import assembly_utility
from app.pipeline.taxonomy_build.assembly_constraints import allow_cross_family_edge, allow_low_trust_repair_edge


def test_utility_prefers_a_root_of_the_same_family():
    ctx = SimpleNamespace(
        family_map={"model": ("model",), "palm model": ("model",), "other": ("other",)},
        family_roots={"model": "model"},
        backbone_roots=("model",),
    )

    def utility(parent, degree=0):
        edge = {"hypernym": parent, "hyponym": "palm model", "score": 0.78}
        return assembly_utility(ctx, edge, base_utility=0.78, cross_component=True, parent_degree=degree)

    assert utility("model") > 0.9 > utility("other")
    assert utility("model", degree=10) < utility("model")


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


RELATED = {"lexical_similarity": 0.3, "semantic_similarity": 0.5}


@pytest.mark.parametrize(
    ("method", "features", "ranker_score", "expected"),
    [
        ("hearst", {}, None, (True, None)),  # only links made for connectivity need a second opinion
        ("component_anchor_bridge", {}, 0.9, (False, "low_trust_anchor_signal")),
        ("component_anchor_bridge", {"same_head": 1.0, "semantic_similarity": 0.5}, 0.5, (False, "low_trust_ranker_gate")),
        ("component_anchor_bridge", {"same_head": 1.0, "semantic_similarity": 0.1}, 0.9, (False, "low_trust_anchor_signal")),
        ("component_anchor_bridge", {"same_head": 1.0, "semantic_similarity": 0.5}, 0.9, (True, None)),
        ("component_bridge", {}, 0.9, (False, "low_trust_bridge_signal")),
        ("component_bridge", {"semantic_similarity": 0.75}, 0.85, (True, None)),
        ("component_bridge", RELATED, None, (False, "low_trust_ranker_gate")),
        ("component_bridge", RELATED, 0.7, (True, None)),
        ("orphan_safe_link", {}, 0.9, (False, "low_trust_repair_signal")),
        ("orphan_safe_link", {"semantic_similarity": 0.7}, 0.85, (True, None)),
        ("orphan_safe_link", RELATED, 0.62, (False, "low_trust_ranker_gate")),
        ("orphan_safe_link", {"same_head": 1.0}, 0.63, (True, None)),
    ],
)
def test_connectivity_link_needs_evidence_and_the_ranker(method, features, ranker_score, expected):
    ctx = SimpleNamespace(
        settings=SimpleNamespace(enable_hypernym_ranker=True, hypernym_ranker_min_score=0.6),
        family_map={"a": ("a",), "b": ("b",)},
        family_roots={},
    )

    assert allow_low_trust_repair_edge(
        ctx, parent="a", child="b", method=method, features=features, ranker_score=ranker_score
    ) == expected
