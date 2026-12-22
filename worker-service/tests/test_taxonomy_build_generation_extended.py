from types import SimpleNamespace
import uuid

import pytest

from app.pipeline.llm_client import LlmEdgeJudgment
from app.pipeline.taxonomy_build import build_generation
from app.pipeline.taxonomy_build import llm_edge_judge
from app.pipeline.taxonomy_build.concept_normalization import build_concept_metadata


def _concept(label, lang="en"):
    return SimpleNamespace(id=uuid.uuid4(), canonical=label, lang=lang, score=0.8)


def _ctx(method="hybrid", **settings_overrides):
    concepts = [
        _concept("energy", "en"),
        _concept("battery storage", "en"),
        _concept("grid battery storage", "en"),
    ]
    concept_map = {c.canonical: c for c in concepts}
    settings = SimpleNamespace(
        sim_threshold=0.55,
        parent_pool_size=2,
        max_children_per_parent=2,
        adaptive_percentile=50,
        min_parent_doc_freq=1,
        adaptive_edge_accept_percentile=50,
        adaptive_thresholds_enabled=False,
        evidence_linking_enabled=True,
        edge_ranker_enabled=False,
        edge_ranker_min_confidence=0.7,
        edge_ranker_blend_alpha=0.5,
        enable_hypernym_ranker=False,
        hypernym_ranker_min_score=0.6,
        hypernym_ranker_top_k=8,
        hypernym_ranker_require_family_compatibility=True,
        llm_edge_judge_enabled=False,
        llm_max_candidates_per_job=80,
        llm_min_risk_score=0.45,
        llm_near_threshold_margin=0.08,
        llm_prompt_evidence_top_k=4,
        llm_score_blend_alpha=0.25,
        llm_accept_confidence=0.70,
        llm_reverse_confidence=0.80,
        llm_reject_confidence=0.75,
        global_selector_enabled=True,
        max_depth=4,
    )
    for key, value in settings_overrides.items():
        setattr(settings, key, value)
    return SimpleNamespace(
        session=SimpleNamespace(),
        job_id="job-1",
        collection_id="col-1",
        taxonomy_version_id="tax-1",
        params={},
        settings=settings,
        concepts=concepts,
        concept_map=concept_map,
        concept_doc_freq={"energy": 7, "battery storage": 5, "grid battery storage": 3},
        concept_scores={c.canonical: c.score for c in concepts},
        lang_groups={"en": [SimpleNamespace(text="energy such as battery storage", lang="en", document_id="doc-1")]},
        lang_counts={"en": 1},
        dominant_lang="en",
        concept_labels=list(concept_map.keys()),
        method=method,
        threshold_profile_id="profile-1",
        threshold_profile={"hearst": 0.6},
        ranker=None,
        evidence_index={},
        concept_metadata=build_concept_metadata(
            concepts,
            {"energy": 7, "battery storage": 5, "grid battery storage": 3},
            {c.canonical: c.score for c in concepts},
        ),
        alias_groups={},
        family_map={
            "energy": ("energy",),
            "battery storage": ("energy",),
            "grid battery storage": ("energy",),
        },
        family_assignments={},
        family_roots={"energy": "energy"},
        backbone_roots=("energy",),
        primary_family_by_concept={
            "energy": "energy",
            "battery storage": "energy",
            "grid battery storage": "energy",
        },
        cooccurrence={("energy", "battery storage"): 0.45},
    )


def test_extract_edge_features_candidate_log_and_risk_are_populated():
    ctx = _ctx()
    edge = {
        "hypernym": "energy",
        "hyponym": "battery storage",
        "score": 0.74,
        "evidence": [
            {"semantic_similarity": 0.81, "lexical_similarity": 0.25},
            {"cosine_similarity": 0.77},
        ],
    }

    features = build_generation.extract_edge_features(
        ctx,
        edge,
        parent_degree={"energy": 2},
    )
    log = build_generation.build_candidate_log(
        ctx,
        edge,
        features,
        decision="accepted",
        rejection_reason=None,
        min_score=0.55,
        ranker_score=0.8,
        evidence_score=0.7,
    )

    assert features["lang"] == "en"
    assert features["semantic_similarity"] == 0.81
    assert features["cooccurrence_support"] == 0.45
    assert log["parent_label"] == "energy"
    assert log["parent_concept_id"] == str(ctx.concept_map["energy"].id)
    assert log["feature_vector"]["ranker_score"] == 0.8
    assert log["feature_vector"]["evidence_score"] == 0.7
    assert 0.0 <= log["risk_score"] <= 1.0


def test_predict_ranker_score_handles_probability_predictions_and_failures():
    class ProbaModel:
        feature_names_in_ = ["base_score", "semantic_similarity"]

        def predict_proba(self, vector):
            assert vector == [[0.7, 0.9]]
            return [[0.15, 0.85]]

    class BrokenModel:
        def predict(self, _vector):
            raise RuntimeError("boom")

    ctx = _ctx()
    ctx.settings.edge_ranker_enabled = True
    ctx.ranker = {"model": ProbaModel()}

    score = build_generation.predict_ranker_score(
        ctx,
        {
            "parent_label": "energy",
            "child_label": "battery storage",
            "base_score": 0.7,
            "semantic_similarity": 0.9,
            "method": "hearst",
        },
    )

    assert score == 0.85
    ctx.ranker = BrokenModel()
    assert build_generation.predict_ranker_score(
        ctx,
        {"parent_label": "energy", "child_label": "battery storage", "base_score": 0.1},
    ) is None


@pytest.mark.parametrize(
    ("method", "sources"),
    [
        ("hearst", ["hearst"]),
        ("embedding", ["embedding_clustering", "lexical_specialization"]),
        # Clustering finds terms that are close, not kinds of each other, so hybrid does without it.
        ("hybrid", ["hearst", "lexical_specialization"]),
    ],
)
def test_method_chooses_the_sources_of_relations(monkeypatch, method, sources):
    ctx = _ctx(method)
    events = []

    def source(name):
        edge = {"hypernym": "energy", "hyponym": "battery storage", "score": 0.8, "evidence": {"method": name}}
        return lambda *_args, **_kwargs: [edge]

    monkeypatch.setattr(build_generation, "pattern_pairs", source("hearst"))
    monkeypatch.setattr(build_generation, "head_noun_pairs", source("lexical_specialization"))
    monkeypatch.setattr(build_generation, "build_embedding_hierarchy", source("embedding_clustering"))
    monkeypatch.setattr(build_generation, "add_job_event", lambda _session, _job_id, _level, message: events.append(message))
    monkeypatch.setattr(build_generation, "update_job_status", lambda *_args, **_kwargs: None)

    pairs = build_generation.build_all_relation_candidates(ctx)

    assert [pair["evidence"]["method"] for pair in pairs] == sources
    assert len(events) == len(sources)


def test_relations_stated_in_the_text_keep_their_score(monkeypatch):
    ctx = _ctx()
    monkeypatch.setattr(build_generation, "add_job_event", lambda *_args, **_kwargs: None)
    stated = {"hypernym": "energy", "hyponym": "voltage", "score": 0.8, "evidence": {"method": "hearst", "snippet": "..."}}
    doubtful = {"hypernym": "energy", "hyponym": "current", "score": 0.6, "evidence": {"method": "hearst"}}
    repeated = {"hypernym": "energy", "hyponym": "voltage", "score": 0.9, "evidence": {"method": "lexical_specialization"}}

    state = build_generation.build_initial_state(ctx, [stated, doubtful, repeated])

    (edge,) = state.unique_pairs
    assert (edge["hyponym"], edge["score"]) == ("voltage", 0.9)
    assert [item["method"] for item in edge["evidence"]] == ["hearst", "lexical_specialization"]
    assert [log["rejection_reason"] for log in state.candidate_logs if log["decision"] != "accepted"] == ["score_below_threshold"]


def test_build_initial_state_accepts_rejects_and_defers_soft_failures(monkeypatch):
    ctx = _ctx()
    pairs = [
        {"hypernym": "energy", "hyponym": "battery storage", "score": 0.82, "evidence": {"method": "hearst"}},
        {"hypernym": "energy", "hyponym": "grid battery storage", "score": 0.41, "evidence": {"method": "hearst"}},
        {"hypernym": "energy", "hyponym": "voltage", "score": 0.49, "evidence": {"method": "embedding_clustering"}},
    ]
    candidate_logs = []

    monkeypatch.setattr(build_generation, "collapse_bidirectional_pairs", lambda current, _freq: current)
    monkeypatch.setattr(build_generation, "remove_cycles", lambda current: current)
    monkeypatch.setattr(build_generation, "adaptive_method_thresholds", lambda _pairs, _score, _pct: {"hearst": 0.5, "embedding_clustering": 0.5})
    monkeypatch.setattr(build_generation, "edge_min_score", lambda edge, _default, _thresholds: 0.5 if edge["hyponym"] != "voltage" else 0.55)
    monkeypatch.setattr(build_generation, "score_hypernym_candidate", lambda **kwargs: kwargs["base_score"] + (0.05 if kwargs.get("evidence_score") else 0.0))
    monkeypatch.setattr(build_generation, "method_weight", lambda _method: 0.7)
    monkeypatch.setattr(build_generation, "predict_ranker_score", lambda _ctx, _features: None)
    monkeypatch.setattr(build_generation, "add_job_event", lambda *_args, **_kwargs: None)

    def fake_reason(edge, _freq, min_score):
        if edge["hyponym"] == "battery storage":
            return None
        if edge["hyponym"] == "grid battery storage":
            return "score_below_threshold"
        assert min_score == 0.55
        return "single_to_single"

    monkeypatch.setattr(build_generation, "edge_rejection_reason", fake_reason)
    original_log_builder = build_generation.build_candidate_log
    monkeypatch.setattr(
        build_generation,
        "build_candidate_log",
        lambda *args, **kwargs: candidate_logs.append(original_log_builder(*args, **kwargs)) or candidate_logs[-1],
    )

    state = build_generation.build_initial_state(ctx, pairs)

    assert len(state.unique_pairs) == 1
    assert state.unique_pairs[0]["hyponym"] == "battery storage"
    assert len(state.connectivity_candidate_pool) == 2
    assert len(state.candidate_logs) == 3
    assert candidate_logs[0]["decision"] == "accepted"
    assert candidate_logs[1]["decision"] == "rejected"


def test_build_initial_state_attaches_llm_evidence_and_features(monkeypatch):
    ctx = _ctx(
        llm_edge_judge_enabled=True,
        llm_max_candidates_per_job=5,
        evidence_linking_enabled=False,
    )
    pairs = [
        {
            "hypernym": "energy",
            "hyponym": "battery storage",
            "score": 0.30,
            "evidence": {"method": "embedding_clustering", "semantic_similarity": 0.55},
        },
    ]

    monkeypatch.setattr(build_generation, "collapse_bidirectional_pairs", lambda current, _freq: current)
    monkeypatch.setattr(build_generation, "remove_cycles", lambda current: current)
    monkeypatch.setattr(build_generation, "adaptive_method_thresholds", lambda *_args: {"embedding_clustering": 0.55})
    monkeypatch.setattr(build_generation, "edge_min_score", lambda *_args: 0.55)
    monkeypatch.setattr(build_generation, "method_weight", lambda _method: 1.0)
    monkeypatch.setattr(build_generation, "predict_ranker_score", lambda _ctx, _features: None)
    monkeypatch.setattr(build_generation, "score_hypernym_candidate", lambda **kwargs: kwargs["base_score"])
    monkeypatch.setattr(build_generation, "add_job_event", lambda *_args, **_kwargs: None)

    def fake_reason(edge, _freq, min_score):
        return None if float(edge["score"]) >= min_score else "score_below_threshold"

    monkeypatch.setattr(build_generation, "edge_rejection_reason", fake_reason)
    monkeypatch.setattr(
        llm_edge_judge,
        "judge_edge",
        lambda *_args, **_kwargs: LlmEdgeJudgment(
            decision="accept",
            confidence=0.9,
            relation="is_a",
            correct_parent=None,
            correct_child=None,
            reason="narrower concept",
            raw={"decision": "accept"},
        ),
    )

    state = build_generation.build_initial_state(ctx, pairs)

    assert len(state.unique_pairs) == 1
    assert state.unique_pairs[0]["score"] >= 0.64
    assert state.unique_pairs[0]["evidence"]["llm"]["decision"] == "accept"
    assert state.candidate_logs[0]["feature_vector"]["llm_decision_accept"] == 1.0
    assert state.candidate_logs[0]["feature_vector"]["llm_score"] > 0.0
    assert state.candidate_logs[0]["evidence"]["llm"]["confidence"] == 0.9
