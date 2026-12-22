from types import SimpleNamespace

from app.pipeline.taxonomy_build.lexical_specialization import (
    extract_domain_head_parent_pairs,
    extract_lexical_specialization_pairs,
)


def _concept(label, score=0.7):
    return SimpleNamespace(canonical=label, score=score)


def test_extract_lexical_specialization_pairs_keeps_stable_head_types():
    concepts = [
        _concept("model", 0.9),
        _concept("decoder model", 0.7),
        _concept("data", 0.9),
        _concept("more data", 0.7),
        _concept("tasks", 0.8),
        _concept("resource tasks", 0.7),
        _concept("small models", 0.6),
    ]
    doc_freq = {
        "model": 8,
        "decoder model": 4,
        "data": 8,
        "more data": 4,
        "tasks": 8,
        "resource tasks": 4,
        "small models": 4,
    }

    pairs = extract_lexical_specialization_pairs(
        concepts,
        doc_freq,
        min_parent_doc_freq=3,
        max_pairs=10,
    )
    keys = {(pair["hypernym"], pair["hyponym"]) for pair in pairs}

    assert ("model", "decoder model") in keys
    assert ("data", "more data") not in keys
    assert ("tasks", "resource tasks") not in keys
    assert ("model", "small models") not in keys


def test_extract_lexical_specialization_pairs_respects_parent_frequency_and_quality():
    concepts = [
        _concept("model", 0.9),
        _concept("decoder model", 0.7),
        _concept("figure", 0.9),
        _concept("architecture figure", 0.7),
    ]
    doc_freq = {
        "model": 2,
        "decoder model": 4,
        "figure": 8,
        "architecture figure": 4,
    }

    pairs = extract_lexical_specialization_pairs(
        concepts,
        doc_freq,
        min_parent_doc_freq=3,
        max_pairs=10,
    )

    assert pairs == []


def test_extract_domain_head_parent_pairs_builds_safe_backbone_edges():
    concepts = [
        _concept("model", 0.9),
        _concept("palm model", 0.7),
        _concept("source models", 0.7),
        _concept("data", 0.8),
        _concept("preference data", 0.7),
        _concept("instruction data", 0.7),
        _concept("target data", 0.7),
        _concept("prompt", 0.8),
        _concept("thought prompt", 0.7),
        _concept("reasoning", 0.8),
        _concept("thought reasoning", 0.7),
    ]
    doc_freq = {
        "model": 12,
        "palm model": 3,
        "source models": 3,
        "data": 12,
        "preference data": 5,
        "instruction data": 4,
        "target data": 4,
        "prompt": 8,
        "thought prompt": 3,
        "reasoning": 8,
        "thought reasoning": 3,
    }

    pairs = extract_domain_head_parent_pairs(
        concepts,
        doc_freq,
        min_parent_doc_freq=3,
        max_pairs=20,
    )
    keys = {(pair["hypernym"], pair["hyponym"]) for pair in pairs}

    assert ("model", "palm model") in keys
    assert ("data", "preference data") in keys
    assert ("data", "instruction data") in keys
    assert ("prompt", "thought prompt") in keys
    assert ("reasoning", "thought reasoning") in keys
    assert ("model", "source models") not in keys
    assert ("data", "target data") not in keys
    assert all(pair["evidence"]["method"] == "domain_head_parent" for pair in pairs)
