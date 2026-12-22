import json
from types import SimpleNamespace

import httpx

from app.pipeline.taxonomy_build import llm_cluster_planner
from app.pipeline.taxonomy_build.llm_cluster_planner import (
    llm_edges_to_pool_items,
    parse_cluster_plan,
    plan_cluster_edges,
)
from app.pipeline.taxonomy_build.quality_objective import candidate_from_pool_item


def test_llm_cluster_planner_is_disabled_by_default():
    ctx = SimpleNamespace(settings=SimpleNamespace(stage_c_llm_cluster_planner_enabled=False))

    assert plan_cluster_edges(ctx, {"model": []}) == []


def test_llm_cluster_planner_enabled_without_client_is_conservative():
    ctx = SimpleNamespace(settings=SimpleNamespace(stage_c_llm_cluster_planner_enabled=True))

    assert plan_cluster_edges(ctx, {"model": []}) == []


def test_parse_cluster_plan_accepts_valid_edges_and_rejects_unknown_terms():
    result = parse_cluster_plan(
        {
            "edges": [
                {"parent": "palm", "child": "palm model", "confidence": 0.9, "reason": "model family"},
                {"parent": "outside", "child": "palm model", "confidence": 0.9},
                {"parent": "palm", "child": "palm", "confidence": 0.9},
                {"parent": "palm", "child": "palm model", "confidence": 0.2},
            ]
        },
        allowed_terms={"palm", "palm model"},
    )

    assert len(result) == 1
    assert result[0]["hypernym"] == "palm"
    assert result[0]["hyponym"] == "palm model"
    assert result[0]["evidence"]["method"] == "llm_cluster_plan"


def test_parse_cluster_plan_rejects_existing_duplicate_edges():
    result = parse_cluster_plan(
        {
            "edges": [
                {"parent": "prompt", "child": "system prompt", "confidence": 0.9},
                {"parent": "prompt", "child": "thought prompt", "confidence": 0.88},
            ]
        },
        allowed_terms={"prompt", "system prompt", "thought prompt"},
        existing_edges={("prompt", "system prompt")},
    )

    assert len(result) == 1
    assert result[0]["hyponym"] == "thought prompt"


def test_llm_cluster_planner_uses_mock_client_and_budget():
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "palm",
                "hyponym": "palm model",
                "score": 0.8,
                "evidence": {"method": "component_bridge"},
            },
            "feature_vector": {},
        }
    )
    ctx = SimpleNamespace(
        settings=SimpleNamespace(
            stage_c_llm_cluster_planner_enabled=True,
            stage_c_llm_repair_budget=1,
            llm_edge_judge_enabled=True,
            stage_c_llm_validate_planned_edges_enabled=False,
        ),
        primary_family_by_concept={
            "palm": "palm",
            "palm model": "palm",
            "language model": "palm",
        },
        concept_doc_freq={"palm": 5, "palm model": 3, "language model": 7},
        concept_scores={"palm": 0.7, "palm model": 0.8, "language model": 0.9},
        llm_cluster_planner_client=lambda payload: {
            "edges": [
                {
                    "parent": "language model",
                    "child": "palm model",
                    "confidence": 0.85,
                    "relation": "is_a",
                    "parent_is_broader_class": True,
                    "child_is_subtype": True,
                    "rejection_category": "none",
                }
            ]
        },
    )

    result = plan_cluster_edges(ctx, {"palm": [candidate]})

    assert len(result) == 1
    assert result[0]["hypernym"] == "language model"
    assert result[0]["hyponym"] == "palm model"

    ctx.settings.stage_c_llm_repair_budget = 0
    assert plan_cluster_edges(ctx, {"palm": [candidate]}) == []


def test_a_plan_gets_more_room_than_a_single_verdict(monkeypatch):
    requests = []

    def reply(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"edges": []}'}}]})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(reply), **kwargs))

    assert llm_cluster_planner._default_cluster_planner_client({"cluster": "palm", "terms": ["palm", "palm model"]}) == '{"edges": []}'
    assert requests[0]["max_tokens"] >= 1200


def test_llm_cluster_planner_sends_components_and_filters_duplicates():
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "prompt",
                "hyponym": "system prompt",
                "score": 0.8,
                "evidence": {"method": "lexical_specialization"},
            },
            "feature_vector": {},
        }
    )
    captured = []

    def client(payload):
        captured.append(payload)
        return {
            "edges": [
                {"parent": "prompt", "child": "system prompt", "confidence": 0.95},
                {
                    "parent": "prompt",
                    "child": "reward modeling",
                    "confidence": 0.86,
                    "relation": "is_a",
                    "parent_is_broader_class": True,
                    "child_is_subtype": True,
                    "rejection_category": "none",
                },
            ]
        }

    ctx = SimpleNamespace(
        settings=SimpleNamespace(
            stage_c_llm_cluster_planner_enabled=True,
            stage_c_llm_repair_budget=2,
            llm_edge_judge_enabled=True,
            stage_c_llm_validate_planned_edges_enabled=False,
        ),
        concept_labels=["prompt", "system prompt", "reward", "reward modeling"],
        primary_family_by_concept={
            "prompt": "prompt",
            "system prompt": "prompt",
            "reward": "reward",
            "reward modeling": "reward",
        },
        concept_doc_freq={"prompt": 10, "system prompt": 3, "reward": 8, "reward modeling": 4},
        concept_scores={},
        llm_cluster_planner_client=client,
    )
    baseline = [
        {"hypernym": "prompt", "hyponym": "system prompt", "score": 1.0, "evidence": {"method": "lexical_specialization"}},
        {"hypernym": "reward", "hyponym": "reward modeling", "score": 1.0, "evidence": {"method": "lexical_specialization"}},
    ]

    result = plan_cluster_edges(ctx, {"prompt": [candidate]}, baseline_edges=baseline)

    assert len(result) == 1
    assert result[0]["hypernym"] == "prompt"
    assert result[0]["hyponym"] == "reward modeling"
    assert result[0]["score"] == 0.86
    assert result[0]["evidence"]["llm_cluster_plan"]["relation"] == "is_a"
    assert result[0]["evidence"]["llm_cluster_validation"]["decision"] == "skipped"
    assert captured[0]["cluster"] == "__global_components__"
    assert {"parent": "prompt", "child": "system prompt"} in captured[0]["existing_edges"]
    assert ["prompt", "system prompt"] in captured[0]["components"]


def test_llm_cluster_planner_batches_large_units_and_continues_after_timeout():
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "model",
                "hyponym": "model card",
                "score": 0.8,
                "evidence": {"method": "lexical_specialization"},
            },
            "feature_vector": {},
        }
    )
    captured = []

    def client(payload):
        captured.append(payload)
        if len(captured) == 1:
            raise TimeoutError("timed out")
        return {
            "edges": [
                {
                    "parent": "model",
                    "child": "palm model",
                    "confidence": 0.91,
                    "relation": "is_a",
                    "parent_is_broader_class": True,
                    "child_is_subtype": True,
                    "rejection_category": "none",
                }
            ]
        }

    ctx = SimpleNamespace(
        settings=SimpleNamespace(
            stage_c_llm_cluster_planner_enabled=True,
            stage_c_llm_repair_budget=2,
            stage_c_llm_planner_max_units=1,
            stage_c_llm_planner_terms_per_request=4,
            stage_c_llm_planner_components_per_request=2,
            stage_c_llm_planner_existing_edges_per_request=2,
            stage_c_llm_planner_max_batches=3,
            stage_c_llm_planner_timeout_seconds=123.0,
            llm_edge_judge_enabled=True,
            stage_c_llm_validate_planned_edges_enabled=False,
        ),
        concept_labels=["model", "model card", "source model", "reward model", "language model", "palm model"],
        primary_family_by_concept={
            "model": "model",
            "model card": "model",
            "source model": "model",
            "reward model": "model",
            "language model": "model",
            "palm model": "model",
        },
        concept_doc_freq={
            "model": 20,
            "model card": 10,
            "source model": 9,
            "reward model": 8,
            "language model": 7,
            "palm model": 6,
        },
        concept_scores={},
        llm_cluster_planner_client=client,
    )

    result = plan_cluster_edges(ctx, {"model": [candidate]}, baseline_edges=[])

    assert len(captured) == 2
    assert all(len(payload["terms"]) <= 4 for payload in captured)
    assert captured[0]["timeout_seconds"] == 123.0
    assert captured[0]["batch_index"] == 1
    assert captured[1]["batch_index"] == 2
    assert result[0]["hypernym"] == "model"
    assert result[0]["hyponym"] == "palm model"


def test_parse_cluster_plan_strict_contract_rejects_related_edges():
    result = parse_cluster_plan(
        {
            "edges": [
                {
                    "parent": "ai feedback",
                    "child": "preference data",
                    "confidence": 0.95,
                    "relation": "related",
                    "parent_is_broader_class": False,
                    "child_is_subtype": False,
                    "rejection_category": "not_subtype",
                },
                {
                    "parent": "model",
                    "child": "preference model",
                    "confidence": 0.9,
                    "relation": "is_a",
                    "parent_is_broader_class": True,
                    "child_is_subtype": True,
                    "rejection_category": "none",
                },
            ]
        },
        allowed_terms={"ai feedback", "preference data", "model", "preference model"},
        strict_contract=True,
    )

    assert [(edge["hypernym"], edge["hyponym"]) for edge in result] == [("model", "preference model")]


def test_llm_cluster_planner_validates_planned_edges_with_second_judge(monkeypatch):
    candidate = candidate_from_pool_item(
        {
            "edge": {
                "hypernym": "prompt",
                "hyponym": "system prompt",
                "score": 0.8,
                "evidence": {"method": "lexical_specialization"},
            },
            "feature_vector": {},
        }
    )

    class Judgment:
        decision = "reject"
        confidence = 0.94
        relation = "related"
        reason = "used-for relation, not subtype"
        rejection_category = "not_subtype"

    monkeypatch.setattr(llm_cluster_planner, "judge_edge", lambda *_args, **_kwargs: Judgment())
    ctx = SimpleNamespace(
        settings=SimpleNamespace(
            stage_c_llm_cluster_planner_enabled=True,
            stage_c_llm_repair_budget=2,
            stage_c_llm_planner_max_units=1,
            llm_edge_judge_enabled=True,
            stage_c_llm_validate_planned_edges_enabled=True,
            stage_c_llm_validate_min_confidence=0.80,
            llm_prompt_evidence_top_k=1,
        ),
        concept_labels=["prompt", "system prompt", "reward modeling"],
        primary_family_by_concept={
            "prompt": "prompt",
            "system prompt": "prompt",
            "reward modeling": "reward",
        },
        concept_doc_freq={"prompt": 10, "system prompt": 3, "reward modeling": 4},
        concept_scores={},
        evidence_index={},
        dominant_lang="en",
        llm_cluster_planner_client=lambda _payload: {
            "edges": [
                {
                    "parent": "prompt",
                    "child": "reward modeling",
                    "confidence": 0.92,
                    "relation": "is_a",
                    "parent_is_broader_class": True,
                    "child_is_subtype": True,
                    "rejection_category": "none",
                }
            ]
        },
    )

    result = plan_cluster_edges(ctx, {"prompt": [candidate]}, baseline_edges=[])

    assert result == []


def test_llm_edges_to_pool_items_adds_stage_c_features():
    items = llm_edges_to_pool_items(
        [
            {
                "hypernym": "language model",
                "hyponym": "palm model",
                "score": 0.86,
                "evidence": {
                    "method": "llm_cluster_plan",
                    "llm_cluster_plan": {"confidence": 0.86},
                    "llm_cluster_validation": {
                        "decision": "accept",
                        "confidence": 0.91,
                        "relation": "is_a",
                    },
                },
            }
        ]
    )

    assert items[0]["method"] == "llm_cluster_plan"
    assert items[0]["feature_vector"]["llm_decision_accept"] == 1.0
    assert items[0]["feature_vector"]["semantic_similarity"] == 0.86
    assert items[0]["feature_vector"]["stage_c_llm_validated"] == 1.0
