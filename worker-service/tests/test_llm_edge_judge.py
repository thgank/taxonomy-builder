from types import SimpleNamespace

from app.pipeline.llm_client import LlmEdgeJudgment
from app.pipeline.taxonomy_build import llm_edge_judge


def _ctx(**overrides):
    settings = SimpleNamespace(
        llm_edge_judge_enabled=True,
        llm_max_candidates_per_job=2,
        llm_min_risk_score=0.45,
        llm_near_threshold_margin=0.08,
        llm_prompt_evidence_top_k=2,
        llm_score_blend_alpha=0.25,
        llm_accept_confidence=0.70,
        llm_reverse_confidence=0.80,
        llm_reject_confidence=0.75,
        repair_edge_strong_reject_confidence=0.92,
        repair_edge_strong_reject_categories=(
            "paper_artifact",
            "evaluation_artifact",
            "generic_label",
            "attribute",
            "part_of",
        ),
        repair_edge_low_trust_methods=(
            "component_anchor_bridge",
            "connectivity_repair_fallback",
            "component_bridge",
        ),
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    return SimpleNamespace(
        settings=settings,
        concept_labels=["energy", "battery storage", "grid battery"],
        concept_map={
            "energy": object(),
            "battery storage": object(),
            "grid battery": object(),
        },
        evidence_index={
            "energy": [{"snippet": "Energy such as battery storage supports grids."}],
        },
    )


def _item(parent="energy", child="battery storage", score=0.5, min_score=0.55, method="embedding_clustering"):
    return {
        "edge": {
            "hypernym": parent,
            "hyponym": child,
            "score": score,
            "evidence": {"method": method, "semantic_similarity": 0.52},
        },
        "features": {
            "method": method,
            "lang": "en",
            "base_score": score,
            "semantic_similarity": 0.52,
            "lexical_similarity": 0.15,
            "cooccurrence_support": 0.0,
            "parent_validity": 0.9,
            "parent_doc_freq": 3.0,
            "child_doc_freq": 5.0,
            "df_gap": -2.0,
            "token_len_gap": -1.0,
        },
        "final_score": score,
        "min_score": min_score,
        "rejection_reason": "score_below_threshold",
    }


def _judgment(decision, confidence, relation="is_a", correct_parent=None, correct_child=None):
    return LlmEdgeJudgment(
        decision=decision,
        confidence=confidence,
        relation=relation,
        correct_parent=correct_parent,
        correct_child=correct_child,
        reason="fake",
        raw={"decision": decision},
    )


def test_select_llm_candidates_filters_sorts_and_respects_limit():
    ctx = _ctx(llm_max_candidates_per_job=1)
    risky = _item(score=0.49, min_score=0.55)
    safe = _item(score=0.93, min_score=0.55, method="hearst")
    safe["features"]["lexical_similarity"] = 0.95
    safe["features"]["df_gap"] = 4.0
    safe["rejection_reason"] = None

    selected = llm_edge_judge.select_llm_candidates(ctx, [safe, risky])

    assert selected == [risky]


def test_select_llm_candidates_includes_late_stage_low_trust_methods():
    ctx = _ctx(llm_max_candidates_per_job=2)
    late_stage = _item(score=0.76, min_score=0.55, method="component_anchor_bridge")
    late_stage["rejection_reason"] = None
    late_stage["features"]["method"] = "component_anchor_bridge"
    safe = _item(score=0.93, min_score=0.55, method="seed")
    safe["rejection_reason"] = None
    safe["features"]["method"] = "seed"
    safe["features"]["lexical_similarity"] = 0.95
    safe["features"]["df_gap"] = 4.0

    selected = llm_edge_judge.select_llm_candidates(ctx, [safe, late_stage])

    assert selected == [late_stage]


def test_apply_accept_judgment_blends_score_and_adds_features(monkeypatch):
    ctx = _ctx()
    item = _item(score=0.5)
    monkeypatch.setattr(llm_edge_judge, "judge_edge", lambda *_args, **_kwargs: _judgment("accept", 0.9))

    applied = llm_edge_judge.apply_llm_judgment(
        ctx,
        item,
        existing_keys={("energy", "battery storage")},
    )

    assert applied is not None
    assert item["edge"]["score"] >= 0.58
    assert item["features"]["llm_score"] > 0.9
    assert item["features"]["llm_decision_accept"] == 1.0
    assert item["edge"]["evidence"]["llm"]["decision"] == "accept"
    assert item["llm_forced_accept"] is True


def test_apply_reject_judgment_caps_score(monkeypatch):
    ctx = _ctx()
    item = _item(score=0.9)
    monkeypatch.setattr(
        llm_edge_judge,
        "judge_edge",
        lambda *_args, **_kwargs: _judgment("reject", 0.9, relation="not_taxonomic"),
    )

    llm_edge_judge.apply_llm_judgment(ctx, item, existing_keys={("energy", "battery storage")})

    assert item["edge"]["score"] == 0.45
    assert item["features"]["llm_decision_reject"] == 1.0


def test_apply_reject_judgment_keeps_soft_repair_reject_as_soft_signal(monkeypatch):
    ctx = _ctx()
    item = _item(score=0.86, method="component_bridge")
    monkeypatch.setattr(
        llm_edge_judge,
        "judge_edge",
        lambda *_args, **_kwargs: LlmEdgeJudgment(
            decision="reject",
            confidence=0.86,
            relation="not_taxonomic",
            correct_parent=None,
            correct_child=None,
            rejection_category="not_subtype",
            reason="too contextual",
            raw={"decision": "reject"},
        ),
    )

    llm_edge_judge.apply_llm_judgment(ctx, item, existing_keys={("energy", "battery storage")})

    assert item["edge"]["score"] > 0.45
    assert item["features"]["llm_hard_reject"] == 0.0
    assert item["features"]["llm_soft_reject"] == 1.0
    assert item["edge"]["evidence"]["llm"]["hard_reject"] is False


def test_apply_reverse_judgment_reorients_existing_concepts(monkeypatch):
    ctx = _ctx()
    item = _item(parent="energy", child="battery storage", score=0.58)
    monkeypatch.setattr(llm_edge_judge, "judge_edge", lambda *_args, **_kwargs: _judgment("reverse", 0.9, relation="is_a"))

    applied = llm_edge_judge.apply_llm_judgment(
        ctx,
        item,
        existing_keys={("energy", "battery storage")},
    )

    assert applied is not None
    assert applied.reversed is True
    assert item["edge"]["hypernym"] == "battery storage"
    assert item["edge"]["hyponym"] == "energy"
    assert item["features"]["llm_decision_reverse"] == 1.0
    assert item["edge"]["score"] > 0.58  # the judge is sure about the new direction


def test_bad_llm_output_leaves_candidate_unchanged(monkeypatch):
    ctx = _ctx()
    item = _item(score=0.58)
    original = dict(item["edge"])
    monkeypatch.setattr(llm_edge_judge, "judge_edge", lambda *_args, **_kwargs: None)

    assert llm_edge_judge.apply_llm_judgment(ctx, item, existing_keys=set()) is None
    assert item["edge"] == original


def test_build_judge_payload_contains_strict_precision_contract():
    ctx = _ctx()
    payload = llm_edge_judge.build_judge_payload(ctx, _item()["edge"], _item()["features"])
    prompt = payload["messages"][1]["content"]

    assert "rejection_category" in prompt
    assert "paper artifacts" in prompt
    assert "contextual phrases" in prompt
    assert "attribute/value relations" in prompt
    assert "stable subtype" in prompt


def test_apply_llm_to_candidates_propagates_high_confidence_reject(monkeypatch):
    ctx = _ctx(llm_max_candidates_per_job=1)
    judged = _item(score=0.9, method="embedding_clustering")
    duplicate = _item(score=0.88, method="hearst")
    duplicate["rejection_reason"] = None
    duplicate["features"]["method"] = "hearst"
    monkeypatch.setattr(
        llm_edge_judge,
        "judge_edge",
        lambda *_args, **_kwargs: _judgment("reject", 0.95, relation="not_taxonomic"),
    )

    applied = llm_edge_judge.apply_llm_to_candidates(ctx, [judged, duplicate])

    assert applied == 1
    assert judged["llm_forced_reject"] is True
    assert duplicate["llm_forced_reject"] is True
    assert duplicate["rejection_reason"] == "llm_reject"
    assert duplicate["edge"]["score"] == 0.45
    assert duplicate["edge"]["evidence"]["llm"]["propagated"] is True


def test_unavailable_model_is_reported(monkeypatch):
    events = []
    monkeypatch.setattr(llm_edge_judge, "judge_edge", lambda payload, http_client=None: None)
    monkeypatch.setattr(llm_edge_judge, "add_job_event", lambda session, job_id, level, message: events.append((level, message)))

    assert llm_edge_judge.apply_llm_to_candidates(_ctx(), [_item()]) == 0
    assert events == [("WARN", "LLM edge judge progress: 1/1 candidates, 0 verdicts")]


def test_propagate_llm_verdicts_prefers_accept_over_soft_reject_when_confidence_is_close():
    ctx = _ctx()
    accept_item = _item(parent="energy", child="battery storage", score=0.8)
    reject_item = _item(parent="energy", child="battery storage", score=0.8)
    accept = _judgment("accept", 0.91, relation="is_a")
    reject = _judgment("reject", 0.88, relation="not_taxonomic")
    accept_item["llm_judgment"] = accept
    accept_item["llm_score"] = llm_edge_judge.llm_score_from_judgment(accept)
    reject_item["llm_judgment"] = reject
    reject_item["llm_score"] = llm_edge_judge.llm_score_from_judgment(reject)

    llm_edge_judge.propagate_llm_verdicts(ctx, [accept_item, reject_item])

    assert accept_item.get("llm_forced_reject") is not True
    assert reject_item.get("llm_forced_reject") is not True
    assert accept_item["llm_forced_accept"] is True
    assert reject_item["edge"]["evidence"]["llm"]["decision"] == "accept"


def test_propagate_llm_verdicts_keeps_soft_repair_reject_non_forcing():
    ctx = _ctx()
    judged = _item(parent="energy", child="battery storage", score=0.8, method="component_bridge")
    duplicate = _item(parent="energy", child="battery storage", score=0.78, method="component_bridge")
    reject = LlmEdgeJudgment(
        decision="reject",
        confidence=0.88,
        relation="not_taxonomic",
        correct_parent=None,
        correct_child=None,
        rejection_category="not_subtype",
        reason="borderline",
        raw={"decision": "reject"},
    )
    judged["llm_judgment"] = reject
    judged["llm_score"] = llm_edge_judge.llm_score_from_judgment(reject)

    llm_edge_judge.propagate_llm_verdicts(ctx, [judged, duplicate])

    assert judged.get("llm_forced_reject") is not True
    assert duplicate.get("llm_forced_reject") is not True
    assert duplicate["edge"]["score"] > 0.45
    assert duplicate["edge"]["evidence"]["llm"]["hard_reject"] is False


def test_should_judge_candidate_skips_strong_lexical_specialization():
    ctx = _ctx()
    item = _item(parent="sentence", child="universal sentence", score=0.74, min_score=0.68, method="component_bridge")
    item["features"]["method"] = "component_bridge"
    item["features"]["semantic_similarity"] = 0.66
    item["features"]["lexical_similarity"] = 0.33
    item["features"]["parent_validity"] = 0.88
    item["rejection_reason"] = None

    assert llm_edge_judge.should_judge_candidate(
        ctx,
        item["edge"],
        item["features"],
        item["final_score"],
        item["min_score"],
        item["rejection_reason"],
    ) is False


def test_should_judge_candidate_skips_stable_single_token_lexical_specialization():
    ctx = _ctx()
    item = _item(parent="model", child="decoder model", score=0.64, min_score=0.62, method="lexical_specialization")
    item["features"]["method"] = "lexical_specialization"
    item["features"]["semantic_similarity"] = 0.72
    item["features"]["lexical_similarity"] = 0.55
    item["features"]["parent_validity"] = 0.82
    item["rejection_reason"] = None

    assert llm_edge_judge.should_judge_candidate(
        ctx,
        item["edge"],
        item["features"],
        item["final_score"],
        item["min_score"],
        item["rejection_reason"],
    ) is False


def test_should_judge_candidate_skips_domain_head_parent_edges():
    ctx = _ctx()
    item = _item(parent="model", child="palm model", score=0.60, min_score=0.62, method="domain_head_parent")
    item["features"]["method"] = "domain_head_parent"
    item["features"]["semantic_similarity"] = 0.35
    item["features"]["lexical_similarity"] = 0.50
    item["features"]["parent_validity"] = 0.90
    item["rejection_reason"] = "score_below_threshold"

    assert llm_edge_judge.should_judge_candidate(
        ctx,
        item["edge"],
        item["features"],
        item["final_score"],
        item["min_score"],
        item["rejection_reason"],
    ) is False


def test_should_judge_candidate_skips_family_backbone_edges():
    ctx = _ctx()
    item = _item(parent="model", child="palm model", score=0.74, min_score=0.64, method="family_backbone")
    item["features"]["method"] = "family_backbone"
    item["rejection_reason"] = None

    assert llm_edge_judge.should_judge_candidate(
        ctx,
        item["edge"],
        item["features"],
        item["final_score"],
        item["min_score"],
        item["rejection_reason"],
    ) is False
