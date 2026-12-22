import pytest

from app.pipeline.taxonomy_build import pair_ops


def test_edge_rank_method_weight_and_collapse_bidirectional_pairs():
    concept_doc_freq = {"energy": 6, "battery storage": 4, "storage": 2}
    forward = {"hypernym": "energy", "hyponym": "battery storage", "score": 0.62}
    backward = {"hypernym": "battery storage", "hyponym": "energy", "score": 0.71}

    collapsed = pair_ops.collapse_bidirectional_pairs([forward, backward], concept_doc_freq)

    assert pair_ops.method_weight("component_bridge") == 0.58
    assert len(collapsed) == 1
    assert collapsed[0]["hypernym"] == "energy"


def test_compute_pair_cooccurrence_builds_discounted_support_scores():
    support = pair_ops.compute_pair_cooccurrence([{"energy", "storage"}, {"energy", "storage", "grid"}, {"grid"}])

    assert support["energy", "storage"] == support["storage", "energy"] == 1.0
    assert support["energy", "grid"] == 0.5
    # Words that are everywhere share chunks by chance.
    common = pair_ops.compute_pair_cooccurrence([{"energy", "storage"}] * 2 + [{"energy"}] * 50)
    assert common["energy", "storage"] == pytest.approx(0.5)
    assert pair_ops.compute_pair_cooccurrence([{"energy"}, set()]) == {}


def test_connectivity_and_hubness_helpers_preserve_critical_edges():
    concept_doc_freq = {
        "energy": 8,
        "battery storage": 5,
        "microgrid": 4,
        "solar storage": 3,
        "wind storage": 3,
    }
    pairs = [
        {"hypernym": "energy", "hyponym": "battery storage", "score": 0.8},
        {"hypernym": "energy", "hyponym": "microgrid", "score": 0.75},
        {"hypernym": "energy", "hyponym": "solar storage", "score": 0.7},
        {"hypernym": "energy", "hyponym": "wind storage", "score": 0.68},
    ]

    critical = pair_ops.connectivity_critical_edge_keys(pairs, list(concept_doc_freq.keys()), concept_doc_freq)
    capped = pair_ops.cap_protected_edge_keys_by_parent(pairs, critical, concept_doc_freq, max_per_parent=2)
    limited = pair_ops.limit_parent_hubness(pairs, concept_doc_freq, max_children_per_parent=2, protected_edge_keys=capped)

    assert ("energy", "battery storage") in critical
    assert len(capped) <= 2
    assert len(limited) <= 3
