"""Numbers that describe a built taxonomy. The stage as a whole runs in test_pipeline_end_to_end.py."""
from types import SimpleNamespace

import pytest

from app.pipeline import evaluation
from app.pipeline.evaluation import (
    _compute_cross_lang_consistency,
    _compute_edge_confidence_stats,
    _compute_graph_connectivity_metrics,
    _compute_manual_review_metrics,
    _compute_precision_proxy_metrics,
    _compute_quality_score_10,
    _compute_risk_metrics,
    _compute_structural_metrics,
)


def _concepts(labels, lang="en"):
    """The label is the id as well."""
    return [SimpleNamespace(id=f"{lang}:{label}", canonical=label, lang=lang) for label in labels.split(", ")]


def _edge(pair, score=0.8, method="lexicon", lang="en", approved=None, **evidence):
    parent, child = (f"{lang}:{label}" for label in pair.split(" > "))
    found = [{"method": method, **evidence}]
    return SimpleNamespace(parent_concept_id=parent, child_concept_id=child, score=score, approved=approved, evidence=found)


def test_structure_of_a_tree():
    terms = _concepts("animal, mammal, cat, dog, stone")
    edges = [_edge("entity > animal"), _edge("animal > mammal"), _edge("mammal > cat"), _edge("mammal > dog")]

    result = _compute_structural_metrics(terms, edges, {"en:cat", "en:stone"})

    assert (result["total_concepts"], result["added_classes"], result["total_edges"]) == (5, 1, 4)
    assert (result["root_count"], result["leaf_count"], result["orphan_count"]) == (1, 2, 1)
    assert (result["max_depth"], result["avg_depth"]) == (3, 1.8)
    assert (result["max_branching_factor"], result["avg_branching_factor"]) == (2, 1.33)
    assert (result["coverage"], result["coverage_candidate_set"]) == (0.8, 0.5)
    assert result["by_language"]["en"] == {
        "concepts": 5, "connected": 4, "coverage": 0.8, "min_coverage_target": 0.45, "meets_min_coverage": True,
    }  # fmt: skip


def test_structure_without_edges_or_terms():
    alone = _compute_structural_metrics(_concepts("cat, dog"), [])

    assert (alone["orphan_count"], alone["coverage"], alone["max_depth"], alone["root_count"]) == (2, 0.0, 0, 0)
    assert _compute_structural_metrics([], []) == {"error": "no_concepts"}


def test_edge_confidence():
    edges = [_edge("a > b", 0.1), _edge("a > c", 0.4, "hearst"), _edge("a > d", 0.95, "hearst"), _edge("a > e", None)]

    result = _compute_edge_confidence_stats(edges)

    assert (result["count"], result["scored"], result["min_score"], result["max_score"]) == (4, 3, 0.1, 0.95)
    assert result["avg_score"] == pytest.approx(0.4833)
    assert result["score_distribution"] == {"0.0-0.3": 1, "0.3-0.5": 1, "0.5-0.7": 0, "0.7-0.9": 0, "0.9-1.0": 1}
    assert result["method_distribution"] == {"lexicon": 2, "hearst": 2}
    assert _compute_edge_confidence_stats([]) == {"count": 0, "scored": 0}
    assert _compute_edge_confidence_stats(edges[:1])["std_dev"] == 0.0


def test_connectivity_for_all_for_candidates_and_by_language():
    concepts = [*_concepts("energy, storage, grid"), *_concepts("энергия, сақтау", "kk")]
    edges = [_edge("energy > storage"), _edge("энергия > сақтау", lang="kk"), _edge("energy > deleted")]

    result = _compute_graph_connectivity_metrics(concepts, edges, {"en:storage", "en:grid"})

    everything = result["all_concepts"]
    assert (everything["denominator"], everything["edge_count"]) == (5, 2)
    assert (everything["connected_concept_count"], everything["disconnected_concept_count"]) == (4, 1)
    assert (everything["largest_component_ratio"], everything["connected_largest_component_ratio"]) == (0.4, 0.5)
    assert (result["candidate_concepts"]["denominator"], result["candidate_concepts"]["edge_count"]) == (2, 0)
    assert result["by_language"]["kk"]["all_concepts"]["edge_count"] == 1


def test_risks():
    concepts = _concepts("language model, model, alone, action or activity, activity")
    edges = [
        _edge("language model > model", 0.6),
        _edge("entity > action or activity", 0.9, "category"),
        _edge("action or activity > activity", 0.9),  # the words of a category say nothing about the direction
    ]
    graph = _compute_graph_connectivity_metrics(concepts, edges, set())["all_concepts"]

    result = _compute_risk_metrics(concepts, edges, graph)

    assert (result["component_count"], result["nontrivial_component_count"], result["isolated_components_count"]) == (3, 2, 1)
    assert result["fragmentation_index"] == 0.6
    assert (result["low_score_edge_count"], result["low_score_edge_ratio"]) == (1, 0.3333)
    assert result["orientation_risk_examples"] == [{"parent": "language model", "child": "model", "score": 0.6}]


def test_reviews_of_people():
    result = _compute_manual_review_metrics([_edge("a > b", approved=verdict) for verdict in (True, True, False, None)])

    assert (result["reviewed_edges"], result["approved_edges"], result["rejected_edges"]) == (3, 2, 1)
    assert result["manual_disagreement_rate"] == 0.3333


def test_languages_that_contradict_each_other():
    concepts = [c for lang in ("en", "ru") for c in _concepts("energy system, storage, battery", lang)]
    edges = [
        _edge("storage > battery"),
        _edge("storage > battery", lang="ru"),
        _edge("energy system > storage"),
        _edge("storage > energy system", lang="ru"),
        _edge("energy system > battery"),
    ]

    result = _compute_cross_lang_consistency(concepts, edges)

    # The contradicting pair is seen from both sides.
    assert (result["comparable_pairs"], result["consistent_pairs"], result["meets_target"]) == (3, 1, False)
    assert {tuple(c["pair"].values()) for c in result["sample_conflicts"]} == {
        ("energy system", "storage"),
        ("storage", "energy system"),
    }
    assert _compute_cross_lang_consistency([], [])["cross_lang_consistency"] == 1.0


def test_doubts_about_edges():
    edges = [
        _edge("vehicle > car", llm={"decision": "accept"}),
        _edge("vehicle > wheel", llm={"decision": "reject"}),
        _edge("artifact > road", llm={"decision": "reject", "rejected_parent": "vehicle"}),  # settled by moving it
        _edge("model > table"),
    ]

    result = _compute_precision_proxy_metrics(_concepts("vehicle, car, wheel, artifact, road, model, table"), edges)

    assert (result["llm_accept_selected_count"], result["llm_reject_selected_count"]) == (1, 1)
    assert (result["generic_label_edge_count"], result["generic_label_edge_ratio"]) == (1, 0.25)
    assert result["examples"]["llm_reject_selected"] == [{"parent": "vehicle", "child": "wheel", "score": 0.8}]


def _score(coverage=0.9, **changes):
    numbers = {
        "largest_component_ratio": 0.9, "connected_largest_component_ratio": 1.0, "hubness": 5.0,
        "fragmentation_index": 0.1, "low_score_edge_ratio": 0.1, "manual_disagreement_rate": 0.0,
        "llm_reject_selected_ratio": 0.0, "llm_accept_selected_ratio": 0.0, "generic_label_edge_ratio": 0.0, **changes,
    }  # fmt: skip
    return _compute_quality_score_10({"coverage_candidate_set": coverage}, numbers, numbers, numbers, numbers)


@pytest.mark.parametrize(
    "worse",
    [
        {"coverage": 0.5}, {"largest_component_ratio": 0.3}, {"connected_largest_component_ratio": 0.3}, {"hubness": 60.0},
        {"fragmentation_index": 0.7}, {"low_score_edge_ratio": 0.8}, {"manual_disagreement_rate": 0.5},
        {"llm_reject_selected_ratio": 0.2}, {"generic_label_edge_ratio": 0.3},
    ],
)  # fmt: skip
def test_every_flaw_lowers_the_score(worse):
    assert 0 < _score(**worse) < _score() < _score(llm_accept_selected_ratio=1.0) <= 10


def test_empty_collection_is_evaluated_as_well(monkeypatch):
    version = SimpleNamespace(quality_metrics=None)
    monkeypatch.setattr(evaluation, "_load", lambda *args: ([], [], [], {}))
    monkeypatch.setattr(evaluation, "is_job_cancelled", lambda *args: False)
    done = []
    for name in ("add_job_event", "update_job_status", "update_taxonomy_status"):
        monkeypatch.setattr(evaluation, name, lambda *args, **kwargs: done.append(args[-1]))
    query = SimpleNamespace(filter=lambda *args: SimpleNamespace(first=lambda: version))

    evaluation.handle_evaluate(SimpleNamespace(query=lambda *args: query), {"job_id": 1, "taxonomy_version_id": 2})

    assert version.quality_metrics["structural"]["error"] == "no_concepts"
    assert version.quality_metrics["quality_score_10"] == 0
    assert "READY" in done
