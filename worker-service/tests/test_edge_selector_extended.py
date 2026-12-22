from types import SimpleNamespace
import uuid

from app.pipeline.taxonomy_build import edge_selector


def _concept(label, lang="en"):
    return SimpleNamespace(id=uuid.uuid4(), canonical=label, lang=lang)


def _ctx(**settings_overrides):
    concepts = [
        _concept("energy systems", "en"),
        _concept("battery storage", "en"),
        _concept("finance platform", "en"),
        _concept("credit market", "en"),
    ]
    concept_map = {concept.canonical: concept for concept in concepts}
    settings = SimpleNamespace(
        selector_include_rejected_candidates=False,
        selector_max_edges_factor=1.0,
        selector_parent_cap=2,
        selector_score_floor=0.6,
        selector_min_bridge_score=0.55,
        target_largest_component_ratio=0.9,
        selector_connectivity_bonus=0.08,
        selector_orphan_bonus=0.05,
        hubness_protected_max_per_parent=1,
        max_children_per_parent=3,
        repair_edge_llm_gate_enabled=True,
        repair_edge_require_llm_accept=False,
        repair_edge_min_score_without_llm=0.68,
        repair_edge_min_semantic_without_llm=0.72,
        repair_edge_min_score_with_soft_llm_reject=0.74,
        repair_edge_min_semantic_with_soft_llm_reject=0.80,
        repair_edge_strong_reject_confidence=0.92,
        repair_edge_strong_reject_categories=("paper_artifact", "evaluation_artifact", "generic_label", "attribute", "part_of"),
        repair_edge_low_trust_methods=("component_anchor_bridge", "connectivity_repair_fallback", "component_bridge"),
        enable_hypernym_ranker=False,
        hypernym_ranker_min_score=0.6,
    )
    for key, value in settings_overrides.items():
        setattr(settings, key, value)
    return SimpleNamespace(
        settings=settings,
        concept_map=concept_map,
        concept_doc_freq={
            "energy systems": 9,
            "battery storage": 6,
            "finance platform": 8,
            "credit market": 4,
        },
        concept_labels=list(concept_map.keys()),
        dominant_lang="en",
        taxonomy_version_id="tax-1",
        collection_id="col-1",
        family_map={
            "energy systems": ("energy",),
            "battery storage": ("energy",),
            "finance platform": ("finance",),
            "credit market": ("finance",),
        },
        family_roots={"energy": "energy systems", "finance": "finance platform"},
        primary_family_by_concept={
            "energy systems": "energy",
            "battery storage": "energy",
            "finance platform": "finance",
            "credit market": "finance",
        },
        backbone_roots=("energy systems", "finance platform"),
    )


def _state():
    return SimpleNamespace(
        unique_pairs=[
            {"hypernym": "energy systems", "hyponym": "battery storage", "score": 0.82, "evidence": {"method": "seed"}}
        ],
        candidate_logs=[
            {
                "parent_label": "energy systems",
                "child_label": "finance platform",
                "stage": "candidate_generation",
                "decision": "accepted",
                "method": "component_bridge",
                "final_score": 0.76,
                "feature_vector": {"semantic_similarity": 0.8},
                "evidence": {"method": "component_bridge"},
            },
            {
                "parent_label": "finance platform",
                "child_label": "credit market",
                "stage": "candidate_generation",
                "decision": "rejected",
                "method": "hearst",
                "final_score": 0.58,
                "rejection_reason": "score_below_threshold",
                "feature_vector": {"semantic_similarity": 0.4},
                "evidence": {"method": "hearst"},
            },
        ],
        selector_stats=None,
    )


def test_helper_functions_cover_inference_cycles_and_adjustments():
    ctx = _ctx()
    adjacency = {"energy systems": {"battery storage"}, "battery storage": {"finance platform"}}

    assert edge_selector._infer_lang(ctx, "energy systems", "missing child") == "en"
    assert edge_selector._would_create_cycle(adjacency, "finance platform", "energy systems") is True
    assert edge_selector._would_create_cycle(adjacency, "energy systems", "credit market") is False
    assert edge_selector._method_adjustment("hearst") == 0.03
    assert edge_selector._method_adjustment("component_anchor_bridge") == -0.02
    assert edge_selector._method_adjustment("other") == 0.0


def test_repair_gate_treats_soft_llm_reject_as_stricter_threshold_not_hard_ban():
    ctx = _ctx()
    item = {
        "edge": {
            "hypernym": "energy systems",
            "hyponym": "finance platform",
            "score": 0.79,
            "evidence": {
                "method": "component_bridge",
                "semantic_similarity": 0.83,
                "llm": {
                    "decision": "reject",
                    "confidence": 0.86,
                    "rejection_category": "not_subtype",
                    "hard_reject": False,
                },
            },
        },
        "method": "component_bridge",
        "feature_vector": {
            "semantic_similarity": 0.83,
            "llm_decision_reject": 1.0,
            "llm_soft_reject": 1.0,
        },
    }

    assert edge_selector._repair_gate_rejection(ctx, item) is None


def test_repair_gate_rejects_reversed_lexical_specialization_for_low_trust_edges():
    ctx = _ctx()
    item = {
        "edge": {
            "hypernym": "training tasks",
            "hyponym": "training",
            "score": 0.91,
            "evidence": {"method": "component_bridge"},
        },
        "method": "component_bridge",
        "feature_vector": {"semantic_similarity": 0.91},
    }

    assert edge_selector._repair_gate_rejection(ctx, item) == "repair_reversed_lexical_specialization"


def test_repair_gate_rejects_anchor_bridge_without_structural_signal_under_ranker():
    ctx = _ctx(enable_hypernym_ranker=True)
    item = {
        "edge": {
            "hypernym": "energy systems",
            "hyponym": "battery storage",
            "score": 0.88,
            "evidence": {"method": "component_anchor_bridge", "ranker_score": 0.9},
        },
        "method": "component_anchor_bridge",
        "feature_vector": {
            "semantic_similarity": 0.82,
            "lexical_similarity": 0.0,
            "cooccurrence_support": 0.0,
            "ranker_score": 0.9,
            "same_head": 0.0,
            "child_contains_parent_tokens": 0.0,
            "child_primary_family_root_match": 0.0,
        },
    }

    assert edge_selector._repair_gate_rejection(ctx, item) == "low_trust_anchor_signal"


def test_repair_gate_keeps_structural_component_bridge_under_ranker():
    ctx = _ctx(enable_hypernym_ranker=True)
    item = {
        "edge": {
            "hypernym": "energy systems",
            "hyponym": "battery storage",
            "score": 0.82,
            "evidence": {"method": "component_bridge", "ranker_score": 0.67},
        },
        "method": "component_bridge",
        "feature_vector": {
            "semantic_similarity": 0.77,
            "lexical_similarity": 0.29,
            "cooccurrence_support": 0.01,
            "ranker_score": 0.67,
            "same_head": 1.0,
            "child_contains_parent_tokens": 1.0,
            "child_primary_family_root_match": 0.0,
        },
    }

    assert edge_selector._repair_gate_rejection(ctx, item) is None


def test_repair_gate_keeps_hard_llm_reject_as_blocking():
    ctx = _ctx()
    item = {
        "edge": {
            "hypernym": "energy systems",
            "hyponym": "finance platform",
            "score": 0.92,
            "evidence": {
                "method": "component_bridge",
                "llm": {
                    "decision": "reject",
                    "confidence": 0.95,
                    "rejection_category": "paper_artifact",
                    "hard_reject": True,
                },
            },
        },
        "method": "component_bridge",
        "feature_vector": {
            "semantic_similarity": 0.9,
            "llm_decision_reject": 1.0,
            "llm_hard_reject": 1.0,
        },
    }

    assert edge_selector._repair_gate_rejection(ctx, item) == "llm_reject"


def test_collect_candidate_pool_merges_sources_and_optionally_includes_rejected():
    state = _state()

    pool = edge_selector._collect_candidate_pool(_ctx(), state)
    rejected_pool = edge_selector._collect_candidate_pool(_ctx(selector_include_rejected_candidates=True), state)

    assert len(pool) == 2
    assert len(rejected_pool) == 3
    merged = next(item for item in pool if item["edge"]["hyponym"] == "finance platform")
    assert merged["source_set"] == ["candidate_generation"]
    assert merged["decisions"] == ["accepted"]
    assert merged["feature_vector"]["semantic_similarity"] == 0.8


def test_collect_candidate_pool_skips_invalid_rows_and_updates_existing_payload():
    ctx = _ctx(selector_include_rejected_candidates=True)
    state = SimpleNamespace(
        unique_pairs=[
            {"hypernym": "", "hyponym": "battery storage", "score": 0.8, "evidence": {"method": "seed"}},
            {"hypernym": "energy systems", "hyponym": "missing concept", "score": 0.8, "evidence": {"method": "seed"}},
            {"hypernym": "energy systems", "hyponym": "battery storage", "score": 0.0, "evidence": {"method": "seed"}},
            {"hypernym": "energy systems", "hyponym": "battery storage", "score": 0.51, "evidence": []},
        ],
        candidate_logs=[
            {
                "parent_label": "energy systems",
                "child_label": "battery storage",
                "stage": "stage-a",
                "decision": "accepted",
                "method": "hearst",
                "final_score": 0.40,
                "feature_vector": {"semantic_similarity": 0.5},
                "evidence": [{"method": "hearst"}],
            },
            {
                "parent_label": "energy systems",
                "child_label": "battery storage",
                "stage": "stage-b",
                "decision": "accepted",
                "method": "component_bridge",
                "final_score": 0.81,
                "feature_vector": {"semantic_similarity": 0.9},
                "evidence": "not-a-dict",
            },
            {
                "parent_label": "",
                "child_label": "battery storage",
                "stage": "stage-c",
                "decision": "rejected",
                "method": "hearst",
                "final_score": 0.7,
                "feature_vector": {},
                "evidence": {"method": "hearst"},
            },
        ],
        selector_stats=None,
    )

    pool = edge_selector._collect_candidate_pool(ctx, state)

    assert len(pool) == 1
    item = pool[0]
    assert item["edge"]["score"] == 0.81
    assert item["edge"]["evidence"]["method"] == "component_bridge"
    assert item["source_set"] == ["preselector_graph", "stage-a", "stage-b"]
    assert item["feature_vector"]["semantic_similarity"] == 0.9


def test_collect_candidate_pool_prefers_accepted_features_when_same_pair_reappears():
    ctx = _ctx(selector_include_rejected_candidates=True)
    state = SimpleNamespace(
        unique_pairs=[
            {
                "hypernym": "energy systems",
                "hyponym": "finance platform",
                "score": 0.81,
                "evidence": {"method": "component_bridge"},
            }
        ],
        candidate_logs=[
            {
                "parent_label": "energy systems",
                "child_label": "finance platform",
                "stage": "initial_filter",
                "decision": "rejected",
                "method": "hearst_trigger_fallback",
                "final_score": 0.45,
                "rejection_reason": "score_below_threshold",
                "feature_vector": {
                    "method": "hearst_trigger_fallback",
                    "semantic_similarity": 0.25,
                },
                "evidence": {"method": "hearst_trigger_fallback"},
            },
            {
                "parent_label": "energy systems",
                "child_label": "finance platform",
                "stage": "component_bridging_pass_3",
                "decision": "accepted",
                "method": "component_bridge",
                "final_score": 0.81,
                "feature_vector": {
                    "method": "component_bridge",
                    "semantic_similarity": 0.83,
                },
                "evidence": {"method": "component_bridge"},
            },
        ],
        selector_stats=None,
    )

    pool = edge_selector._collect_candidate_pool(ctx, state)

    assert len(pool) == 1
    item = pool[0]
    assert item["method"] == "component_bridge"
    assert item["edge"]["score"] == 0.81
    assert item["feature_vector"]["method"] == "component_bridge"
    assert "llm_decision_reject" not in item["feature_vector"]


def test_collect_candidate_pool_preserves_hard_llm_reject_signal_across_higher_score_duplicate():
    ctx = _ctx(selector_include_rejected_candidates=True)
    state = SimpleNamespace(
        unique_pairs=[
            {
                "hypernym": "energy systems",
                "hyponym": "finance platform",
                "score": 0.81,
                "evidence": {"method": "component_bridge"},
            }
        ],
        candidate_logs=[
            {
                "parent_label": "energy systems",
                "child_label": "finance platform",
                "stage": "initial_filter",
                "decision": "rejected",
                "method": "hearst_trigger_fallback",
                "final_score": 0.45,
                "rejection_reason": "llm_reject",
                "feature_vector": {
                    "method": "hearst_trigger_fallback",
                    "llm_decision_reject": 1.0,
                    "llm_hard_reject": 1.0,
                    "llm_confidence": 0.95,
                },
                "evidence": {
                    "method": "hearst_trigger_fallback",
                    "llm": {"decision": "reject", "confidence": 0.95, "hard_reject": True},
                },
            },
            {
                "parent_label": "energy systems",
                "child_label": "finance platform",
                "stage": "component_bridging_pass_3",
                "decision": "accepted",
                "method": "component_bridge",
                "final_score": 0.81,
                "feature_vector": {
                    "method": "component_bridge",
                    "semantic_similarity": 0.83,
                },
                "evidence": {"method": "component_bridge"},
            },
        ],
        selector_stats=None,
    )

    pool = edge_selector._collect_candidate_pool(ctx, state)

    assert len(pool) == 1
    item = pool[0]
    assert item["edge"]["score"] == 0.81
    assert item["feature_vector"]["llm_decision_reject"] == 1.0
    assert item["feature_vector"]["llm_hard_reject"] == 1.0


def test_collect_candidate_pool_skips_non_recoverable_rejected_candidates():
    ctx = _ctx(selector_include_rejected_candidates=True)
    state = SimpleNamespace(
        unique_pairs=[],
        candidate_logs=[
            {
                "parent_label": "energy systems",
                "child_label": "finance platform",
                "stage": "initial_filter",
                "decision": "rejected",
                "method": "hearst",
                "final_score": 0.45,
                "rejection_reason": "invalid_parent_label",
                "feature_vector": {"semantic_similarity": 0.2},
                "evidence": {"method": "hearst"},
            },
            {
                "parent_label": "finance platform",
                "child_label": "credit market",
                "stage": "initial_filter",
                "decision": "rejected",
                "method": "hearst",
                "final_score": 0.58,
                "rejection_reason": "score_below_threshold",
                "feature_vector": {"semantic_similarity": 0.4},
                "evidence": {"method": "hearst"},
            },
        ],
        selector_stats=None,
    )

    pool = edge_selector._collect_candidate_pool(ctx, state)

    assert len(pool) == 1
    assert pool[0]["edge"]["hyponym"] == "credit market"


def test_select_edges_prioritizes_quality_then_connectivity(monkeypatch):
    ctx = _ctx()
    pool = [
        {
            "edge": {"hypernym": "energy systems", "hyponym": "battery storage", "score": 0.90, "evidence": {"method": "hearst"}},
            "method": "hearst",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "finance platform", "hyponym": "credit market", "score": 0.88, "evidence": {"method": "hearst"}},
            "method": "hearst",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "energy systems", "hyponym": "finance platform", "score": 0.76, "evidence": {"method": "component_bridge"}},
            "method": "component_bridge",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "battery storage", "hyponym": "energy systems", "score": 0.77, "evidence": {"method": "component_bridge"}},
            "method": "component_bridge",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "energy systems", "hyponym": "credit market", "score": 0.40, "evidence": {"method": "hearst"}},
            "method": "hearst",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
    ]

    monkeypatch.setattr(edge_selector, "parent_validity_score", lambda _label, _freq: 0.9)
    monkeypatch.setattr(edge_selector, "is_low_quality_label", lambda _label: False)
    monkeypatch.setattr(edge_selector, "dedupe_pairs", lambda pairs: pairs)
    monkeypatch.setattr(edge_selector, "remove_cycles", lambda pairs: pairs)
    monkeypatch.setattr(edge_selector, "connectivity_critical_edge_keys", lambda *_args, **_kwargs: set())
    monkeypatch.setattr(edge_selector, "cap_protected_edge_keys_by_parent", lambda _pairs, protected, _freq, max_per_parent=1: protected)
    monkeypatch.setattr(edge_selector, "limit_parent_hubness", lambda pairs, _freq, max_children_per_parent=3, protected_edge_keys=None: pairs)
    monkeypatch.setattr(edge_selector, "collapse_bidirectional_pairs", lambda pairs, _freq: pairs)

    selected, stats = edge_selector._select_edges(ctx, pool)

    keys = {(edge["hypernym"], edge["hyponym"]) for edge in selected}
    assert ("energy systems", "battery storage") in keys
    assert ("finance platform", "credit market") in keys
    assert ("energy systems", "finance platform") in keys
    assert ("battery storage", "energy systems") not in keys
    assert stats["final_lcr"] == 1.0
    assert stats["method_mix"]["hearst"] == 2


def test_select_edges_second_pass_applies_connectivity_filters(monkeypatch):
    ctx = _ctx(
        selector_score_floor=0.8,
        selector_min_bridge_score=0.55,
        target_largest_component_ratio=0.6,
    )
    ctx.concept_labels = [
        "energy systems",
        "battery storage",
        "finance platform",
        "credit market",
        "weak parent",
        "low quality node",
        "isolated node",
    ]
    pool = [
        {
            "edge": {"hypernym": "energy systems", "hyponym": "battery storage", "score": 0.90, "evidence": {"method": "hearst"}},
            "method": "hearst",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "finance platform", "hyponym": "credit market", "score": 0.88, "evidence": {"method": "hearst"}},
            "method": "hearst",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "energy systems", "hyponym": "finance platform", "score": 0.76, "evidence": {"method": "component_bridge"}},
            "method": "component_bridge",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "energy systems", "hyponym": "weak parent", "score": 0.50, "evidence": {"method": "component_bridge"}},
            "method": "component_bridge",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "energy systems", "hyponym": "low quality node", "score": 0.70, "evidence": {"method": "component_bridge"}},
            "method": "component_bridge",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "weak parent", "hyponym": "finance platform", "score": 0.72, "evidence": {"method": "component_bridge"}},
            "method": "component_bridge",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "weak parent", "hyponym": "isolated node", "score": 0.78, "evidence": {"method": "component_bridge"}},
            "method": "component_bridge",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "battery storage", "hyponym": "energy systems", "score": 0.79, "evidence": {"method": "component_bridge"}},
            "method": "component_bridge",
            "decisions": ["rejected"],
            "feature_vector": {},
        },
    ]

    original_component_index = edge_selector._component_index
    call_counter = {"count": 0}

    def staged_component_index(edges, nodes):
        call_counter["count"] += 1
        if call_counter["count"] <= 3:
            return {node: 0 for node in nodes}, {0: set(nodes)}
        return original_component_index(edges, nodes)

    monkeypatch.setattr(edge_selector, "_component_index", staged_component_index)
    monkeypatch.setattr(edge_selector, "parent_validity_score", lambda label, _freq: 0.2 if label == "weak parent" else 0.9)
    monkeypatch.setattr(edge_selector, "is_low_quality_label", lambda label: label == "low quality node")
    monkeypatch.setattr(edge_selector, "dedupe_pairs", lambda pairs: pairs)
    monkeypatch.setattr(edge_selector, "remove_cycles", lambda pairs: pairs)
    monkeypatch.setattr(edge_selector, "connectivity_critical_edge_keys", lambda *_args, **_kwargs: set())
    monkeypatch.setattr(edge_selector, "cap_protected_edge_keys_by_parent", lambda _pairs, protected, _freq, max_per_parent=1: protected)
    monkeypatch.setattr(edge_selector, "limit_parent_hubness", lambda pairs, _freq, max_children_per_parent=3, protected_edge_keys=None: pairs)
    monkeypatch.setattr(edge_selector, "collapse_bidirectional_pairs", lambda pairs, _freq: pairs)

    selected, stats = edge_selector._select_edges(ctx, pool)

    keys = {(edge["hypernym"], edge["hyponym"]) for edge in selected}
    assert ("energy systems", "finance platform") in keys
    assert ("energy systems", "weak parent") not in keys
    assert ("weak parent", "finance platform") not in keys
    assert ("energy systems", "low quality node") not in keys
    assert ("battery storage", "energy systems") not in keys
    assert stats["final_lcr"] >= 0.57


def test_selector_logs_and_apply_global_edge_selector_cover_success_and_fallback(monkeypatch):
    ctx = _ctx()
    state = _state()
    selected = [{"hypernym": "energy systems", "hyponym": "finance platform", "score": 0.76, "evidence": {"method": "component_bridge"}}]
    pool = edge_selector._collect_candidate_pool(_ctx(selector_include_rejected_candidates=True), state)

    logs = edge_selector._selector_logs(
        _ctx(selector_include_rejected_candidates=True),
        pool,
        selected_keys={("energy systems", "finance platform")},
        score_floor=0.6,
    )
    accepted_log = next(log for log in logs if log["child_label"] == "finance platform")
    rejected_log = next(log for log in logs if log["child_label"] == "credit market")
    assert accepted_log["decision"] == "accepted"
    assert rejected_log["rejection_reason"] in {"selector_not_chosen", "selector_score_below_floor"}

    monkeypatch.setattr(edge_selector, "_collect_candidate_pool", lambda _ctx, _state: pool)
    monkeypatch.setattr(
        edge_selector,
        "_select_edges",
        lambda _ctx, _pool, **_kwargs: (
            selected,
            {"pool_size": len(pool), "selected": 1, "final_lcr": 1.0, "method_mix": {"component_bridge": 1}},
        ),
    )

    stats = edge_selector.apply_global_edge_selector(ctx, state)

    assert stats["fallback"] is False
    assert state.unique_pairs == selected
    assert len(state.candidate_logs) >= 2

    fallback_state = _state()
    monkeypatch.setattr(edge_selector, "_collect_candidate_pool", lambda _ctx, _state: pool)
    monkeypatch.setattr(edge_selector, "_select_edges", lambda _ctx, _pool, **_kwargs: ([], {"pool_size": len(pool)}))
    fallback_stats = edge_selector.apply_global_edge_selector(ctx, fallback_state)
    assert fallback_stats["fallback"] is True

    empty_state = _state()
    monkeypatch.setattr(edge_selector, "_collect_candidate_pool", lambda _ctx, _state: [])
    empty_stats = edge_selector.apply_global_edge_selector(ctx, empty_state)
    assert empty_stats["pool_size"] == 0


def test_apply_global_edge_selector_falls_back_on_non_monotonic_regression(monkeypatch):
    ctx = _ctx(selector_include_rejected_candidates=True)
    baseline_edges = [
        {"hypernym": "energy systems", "hyponym": "battery storage", "score": 0.91, "evidence": {"method": "hearst"}},
        {"hypernym": "energy systems", "hyponym": "finance platform", "score": 0.82, "evidence": {"method": "component_bridge"}},
    ]
    state = SimpleNamespace(
        unique_pairs=list(baseline_edges),
        candidate_logs=[],
        selector_stats=None,
    )
    pool = [
        {
            "edge": {"hypernym": "energy systems", "hyponym": "battery storage", "score": 0.91, "evidence": {"method": "hearst"}},
            "method": "hearst",
            "decisions": ["accepted"],
            "feature_vector": {},
            "source_set": ["preselector_graph"],
        }
    ]

    monkeypatch.setattr(edge_selector, "_collect_candidate_pool", lambda _ctx, _state: pool)
    monkeypatch.setattr(
        edge_selector,
        "_select_edges",
        lambda _ctx, _pool, **_kwargs: (
            [pool[0]["edge"]],
            {"pool_size": len(pool), "selected": 1, "final_lcr": 0.5},
        ),
    )

    stats = edge_selector.apply_global_edge_selector(ctx, state)

    assert stats["fallback"] is True
    assert stats["reason"] == "non_monotonic_regression"
    assert state.unique_pairs == baseline_edges


def test_repair_gate_blocks_weak_unjudged_and_llm_rejected_edges(monkeypatch):
    ctx = _ctx(selector_score_floor=0.5, selector_min_bridge_score=0.5)
    pool = [
        {
            "edge": {"hypernym": "energy systems", "hyponym": "battery storage", "score": 0.9, "evidence": {"method": "hearst"}},
            "method": "hearst",
            "decisions": ["accepted"],
            "feature_vector": {},
        },
        {
            "edge": {"hypernym": "energy systems", "hyponym": "finance platform", "score": 0.62, "evidence": {"method": "component_bridge"}},
            "method": "component_bridge",
            "decisions": ["accepted"],
            "feature_vector": {"semantic_similarity": 0.8},
        },
            {
                "edge": {
                    "hypernym": "finance platform",
                    "hyponym": "credit market",
                    "score": 0.92,
                    "evidence": {
                        "method": "component_bridge",
                        "llm": {
                            "decision": "reject",
                            "confidence": 0.95,
                            "rejection_category": "generic_label",
                            "hard_reject": True,
                        },
                    },
                },
                "method": "component_bridge",
                "decisions": ["accepted"],
                "feature_vector": {
                    "semantic_similarity": 0.9,
                    "llm_decision_reject": 1.0,
                    "llm_hard_reject": 1.0,
                },
            },
        ]
    monkeypatch.setattr(edge_selector, "parent_validity_score", lambda _label, _freq: 0.9)
    monkeypatch.setattr(edge_selector, "is_low_quality_label", lambda _label: False)
    monkeypatch.setattr(edge_selector, "dedupe_pairs", lambda pairs: pairs)
    monkeypatch.setattr(edge_selector, "remove_cycles", lambda pairs: pairs)
    monkeypatch.setattr(edge_selector, "connectivity_critical_edge_keys", lambda *_args, **_kwargs: set())
    monkeypatch.setattr(edge_selector, "cap_protected_edge_keys_by_parent", lambda _pairs, protected, _freq, max_per_parent=1: protected)
    monkeypatch.setattr(edge_selector, "limit_parent_hubness", lambda pairs, _freq, max_children_per_parent=3, protected_edge_keys=None: pairs)
    monkeypatch.setattr(edge_selector, "collapse_bidirectional_pairs", lambda pairs, _freq: pairs)

    selected, _stats = edge_selector._select_edges(ctx, pool)
    keys = {(edge["hypernym"], edge["hyponym"]) for edge in selected}

    assert ("energy systems", "battery storage") in keys
    assert ("energy systems", "finance platform") not in keys
    assert ("finance platform", "credit market") not in keys


def test_repair_gate_allows_llm_accepted_low_trust_edge(monkeypatch):
    ctx = _ctx(selector_score_floor=0.5, selector_min_bridge_score=0.5)
    pool = [
        {
            "edge": {
                "hypernym": "energy systems",
                "hyponym": "finance platform",
                "score": 0.62,
                "evidence": {"method": "component_bridge", "llm": {"decision": "accept"}},
            },
            "method": "component_bridge",
            "decisions": ["accepted"],
            "feature_vector": {"semantic_similarity": 0.4, "llm_decision_accept": 1.0},
        },
    ]
    monkeypatch.setattr(edge_selector, "parent_validity_score", lambda _label, _freq: 0.9)
    monkeypatch.setattr(edge_selector, "is_low_quality_label", lambda _label: False)
    monkeypatch.setattr(edge_selector, "dedupe_pairs", lambda pairs: pairs)
    monkeypatch.setattr(edge_selector, "remove_cycles", lambda pairs: pairs)
    monkeypatch.setattr(edge_selector, "connectivity_critical_edge_keys", lambda *_args, **_kwargs: set())
    monkeypatch.setattr(edge_selector, "cap_protected_edge_keys_by_parent", lambda _pairs, protected, _freq, max_per_parent=1: protected)
    monkeypatch.setattr(edge_selector, "limit_parent_hubness", lambda pairs, _freq, max_children_per_parent=3, protected_edge_keys=None: pairs)
    monkeypatch.setattr(edge_selector, "collapse_bidirectional_pairs", lambda pairs, _freq: pairs)

    selected, _stats = edge_selector._select_edges(ctx, pool)

    assert selected == [pool[0]["edge"]]
