from __future__ import annotations

from collections import Counter, defaultdict

from app.pipeline.term_extraction_cleaning import concept_quality_flags
from app.pipeline.taxonomy_build.assembly_constraints import (
    allow_cross_family_edge,
    allow_low_trust_repair_edge,
    family_compatibility_score,
)
from app.pipeline.taxonomy_build.build_types import BuildContext, BuildState
from app.pipeline.taxonomy_build.graph_assembly import (
    assembly_utility,
    select_backbone_seed_edges,
)
from app.pipeline.taxonomy_build.edge_filters import parent_validity_score
from app.pipeline.taxonomy_build.edge_scoring import edge_method
from app.pipeline.taxonomy_build.graph_metrics import (
    components_with_nodes,
    coverage_from_pairs,
    dedupe_pairs,
    edge_key,
    largest_component_ratio_from_pairs,
)
from app.pipeline.taxonomy_build.pair_ops import (
    cap_protected_edge_keys_by_parent,
    collapse_bidirectional_pairs,
    connectivity_critical_edge_keys,
    limit_parent_hubness,
)
from app.pipeline.taxonomy_quality import remove_cycles
from app.pipeline.taxonomy_text import is_low_quality_label, tokenize


DEFAULT_LOW_TRUST_REPAIR_METHODS = {
    "component_anchor_bridge",
    "connectivity_repair_fallback",
    "component_bridge",
}
SELECTOR_RECOVERABLE_REJECTIONS = {
    "score_below_threshold",
    "low_semantic_evidence",
    "single_to_single",
}
_SCORE_EPS = 1e-6


def _infer_lang(ctx: BuildContext, parent_label: str, child_label: str) -> str:
    parent = ctx.concept_map.get(parent_label)
    child = ctx.concept_map.get(child_label)
    lang = (parent.lang if parent else None) or (child.lang if child else None) or ctx.dominant_lang or "en"
    return (lang or "en").lower()[:2]


def _would_create_cycle(adjacency: dict[str, set[str]], parent: str, child: str) -> bool:
    if parent == child:
        return True
    stack = [child]
    visited: set[str] = set()
    while stack:
        node = stack.pop()
        if node == parent:
            return True
        if node in visited:
            continue
        visited.add(node)
        stack.extend(adjacency.get(node, set()) - visited)
    return False


def _component_index(edges: list[dict], nodes: list[str]) -> tuple[dict[str, int], dict[int, set[str]]]:
    comps = components_with_nodes(edges, nodes)
    idx: dict[str, int] = {}
    comp_map: dict[int, set[str]] = {}
    for i, comp in enumerate(comps):
        comp_map[i] = set(comp)
        for n in comp:
            idx[n] = i
    return idx, comp_map


def _method_adjustment(method: str) -> float:
    m = (method or "").lower()
    if m in {"embedding_clustering", "hearst", "hearst_trigger_fallback"}:
        return 0.03
    if m in {"component_bridge", "orphan_safe_link"}:
        return 0.01
    if m in {"component_anchor_bridge", "connectivity_repair_fallback", "hubness_rebalance_reattach"}:
        return -0.02
    return 0.0


def _low_trust_repair_methods(ctx: BuildContext) -> set[str]:
    return set(getattr(ctx.settings, "repair_edge_low_trust_methods", DEFAULT_LOW_TRUST_REPAIR_METHODS))


def _llm_decision(item: dict) -> str | None:
    features = item.get("feature_vector") or {}
    if float(features.get("llm_decision_reject", 0.0) or 0.0) >= 1.0:
        return "reject"
    if float(features.get("llm_decision_accept", 0.0) or 0.0) >= 1.0:
        return "accept"
    evidence = (item.get("edge") or {}).get("evidence") or {}
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        return None
    llm = evidence.get("llm") if isinstance(evidence.get("llm"), dict) else {}
    decision = str(llm.get("decision") or "").strip().lower()
    return decision or None


def _llm_meta(item: dict) -> dict:
    features = item.get("feature_vector") or {}
    evidence = (item.get("edge") or {}).get("evidence") or {}
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        evidence = {}
    llm = evidence.get("llm") if isinstance(evidence.get("llm"), dict) else {}
    confidence = float(features.get("llm_confidence", llm.get("confidence", 0.0)) or 0.0)
    return {
        "decision": str(llm.get("decision") or _llm_decision(item) or "").strip().lower() or None,
        "confidence": confidence,
        "rejection_category": str(llm.get("rejection_category") or "unknown").strip().lower(),
        "hard_reject": bool(
            llm.get("hard_reject")
            or float(features.get("llm_hard_reject", 0.0) or 0.0) >= 1.0
        ),
        "soft_reject": bool(float(features.get("llm_soft_reject", 0.0) or 0.0) >= 1.0),
    }


def _has_hard_concept_flags(label: str) -> bool:
    return bool(concept_quality_flags(label) - {"weak_single_anchor"})


def _llm_signal_priority(feature_vector: dict, evidence: dict | None = None) -> tuple[int, float]:
    llm = evidence.get("llm") if isinstance(evidence, dict) and isinstance(evidence.get("llm"), dict) else {}
    confidence = float(feature_vector.get("llm_confidence", llm.get("confidence", 0.0)) or 0.0)
    if float(feature_vector.get("llm_hard_reject", 0.0) or 0.0) >= 1.0:
        return 4, confidence
    if float(feature_vector.get("llm_decision_reject", 0.0) or 0.0) >= 1.0:
        return 3, confidence
    if float(feature_vector.get("llm_decision_reverse", 0.0) or 0.0) >= 1.0:
        return 2, confidence
    if float(feature_vector.get("llm_decision_accept", 0.0) or 0.0) >= 1.0:
        return 1, confidence
    return 0, confidence


def _merge_feature_vector(current: dict, incoming: dict) -> dict:
    if not current:
        return dict(incoming or {})
    if not incoming:
        return dict(current)
    merged = dict(current)
    current_rank = _llm_signal_priority(current)
    incoming_rank = _llm_signal_priority(incoming)
    if incoming_rank > current_rank:
        merged.update({k: v for k, v in incoming.items() if str(k).startswith("llm_")})
    elif current_rank[0] == 0 and incoming_rank[0] == 0 and len(incoming) > len(current):
        merged = dict(incoming)
    return merged


def _merge_llm_evidence(current: dict, incoming: dict) -> dict:
    merged = dict(current or {})
    current_rank = _llm_signal_priority({}, current)
    incoming_rank = _llm_signal_priority({}, incoming)
    if incoming_rank > current_rank and isinstance(incoming.get("llm"), dict):
        merged["llm"] = dict(incoming["llm"])
    return merged


def _semantic_score(item: dict) -> float:
    features = item.get("feature_vector") or {}
    best = max(
        float(features.get("semantic_similarity", 0.0) or 0.0),
        float(features.get("llm_score", 0.0) or 0.0) if _llm_decision(item) == "accept" else 0.0,
    )
    evidence = (item.get("edge") or {}).get("evidence") or {}
    if isinstance(evidence, list):
        evidence_items = evidence
    else:
        evidence_items = [evidence]
    for ev in evidence_items:
        if not isinstance(ev, dict):
            continue
        for key in ("semantic_similarity", "cosine_similarity", "similarity"):
            best = max(best, float(ev.get(key, 0.0) or 0.0))
    return best


def _is_reversed_lexical_specialization(parent: str, child: str) -> bool:
    parent_tokens = tokenize(parent or "")
    child_tokens = tokenize(child or "")
    if len(parent_tokens) <= len(child_tokens) or not child_tokens:
        return False
    return set(child_tokens).issubset(set(parent_tokens))


def _repair_gate_rejection(ctx: BuildContext, item: dict) -> str | None:
    method = str(item.get("method") or "").lower()
    llm = _llm_meta(item)
    llm_decision = llm["decision"]
    is_low_trust = method in _low_trust_repair_methods(ctx)
    if llm_decision == "reject" and (not is_low_trust or llm["hard_reject"]):
        return "llm_reject"
    if not bool(getattr(ctx.settings, "repair_edge_llm_gate_enabled", True)):
        return None
    if not is_low_trust:
        return None
    edge = item.get("edge") or {}
    features = item.get("feature_vector") or {}
    parent = str(edge.get("hypernym", "") or "").strip()
    child = str(edge.get("hyponym", "") or "").strip()
    if _is_reversed_lexical_specialization(parent, child):
        return "repair_reversed_lexical_specialization"
    if llm_decision == "accept":
        return None
    if bool(getattr(ctx.settings, "enable_hypernym_ranker", False)):
        ranker_score = float(features.get("ranker_score", 0.0) or 0.0)
        if ranker_score <= 0.0:
            evidence = edge.get("evidence") or {}
            if isinstance(evidence, list):
                evidence_items = [item for item in evidence if isinstance(item, dict)]
            elif isinstance(evidence, dict):
                evidence_items = [evidence]
            else:
                evidence_items = []
            for ev in evidence_items:
                ranker_score = max(ranker_score, float(ev.get("ranker_score", 0.0) or 0.0))
        allowed, repair_reason = allow_low_trust_repair_edge(
            ctx,
            parent=parent,
            child=child,
            method=method,
            features=features,
            ranker_score=ranker_score if ranker_score > 0.0 else None,
        )
        if not allowed:
            return repair_reason
    if bool(getattr(ctx.settings, "repair_edge_require_llm_accept", False)):
        return "repair_requires_llm_accept"
    score = float((item.get("edge") or {}).get("score", 0.0) or 0.0)
    score_floor = float(getattr(ctx.settings, "repair_edge_min_score_without_llm", 0.68))
    semantic_floor = float(getattr(ctx.settings, "repair_edge_min_semantic_without_llm", 0.72))
    if llm_decision == "reject":
        score_floor = float(
            getattr(ctx.settings, "repair_edge_min_score_with_soft_llm_reject", score_floor)
        )
        semantic_floor = float(
            getattr(ctx.settings, "repair_edge_min_semantic_with_soft_llm_reject", semantic_floor)
        )
    if score < score_floor:
        return "repair_score_below_llm_gate" if llm_decision != "reject" else "repair_score_below_soft_llm_gate"
    semantic = _semantic_score(item)
    if semantic > 0 and semantic < semantic_floor:
        return "repair_semantic_below_llm_gate" if llm_decision != "reject" else "repair_semantic_below_soft_llm_gate"
    return None


def _mark_low_trust_repair(ctx: BuildContext, item: dict) -> None:
    method = str(item.get("method") or "").lower()
    if method not in _low_trust_repair_methods(ctx) or _llm_decision(item) == "accept":
        return
    evidence = item["edge"].get("evidence", {})
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        evidence = {}
    evidence["low_trust_repair"] = True
    item["edge"]["evidence"] = evidence


def _ranker_bonus(ctx: BuildContext, item: dict) -> float:
    if not bool(getattr(ctx.settings, "enable_hypernym_ranker", False)):
        return 0.0
    features = item.get("feature_vector") or {}
    ranker_score = float(features.get("ranker_score", 0.0) or 0.0)
    if ranker_score <= 0.0:
        evidence = (item.get("edge") or {}).get("evidence") or {}
        if isinstance(evidence, dict):
            ranker_score = float(evidence.get("ranker_score", 0.0) or 0.0)
    if ranker_score <= 0.0:
        return 0.0
    return 0.10 * (ranker_score - 0.5)


def _collect_candidate_pool(ctx: BuildContext, state: BuildState) -> list[dict]:
    include_rejected = bool(ctx.settings.selector_include_rejected_candidates)
    by_key: dict[tuple[str, str], dict] = {}

    def _decision_rank(value: str | None) -> int:
        normalized = str(value or "").strip().lower()
        if normalized == "accepted":
            return 2
        if normalized == "pending":
            return 1
        return 0

    def upsert(
        edge: dict,
        source: str,
        decision: str | None = None,
        feature_vector: dict | None = None,
        explicit_method: str | None = None,
    ) -> None:
        parent = str(edge.get("hypernym", "") or "").strip()
        child = str(edge.get("hyponym", "") or "").strip()
        if not parent or not child:
            return
        if parent not in ctx.concept_map or child not in ctx.concept_map:
            return
        score = float(edge.get("score", 0.0) or 0.0)
        if score <= 0.0:
            return
        key = (parent, child)
        ev = edge.get("evidence", {})
        if isinstance(ev, list):
            ev = ev[0] if ev and isinstance(ev[0], dict) else {}
        if not isinstance(ev, dict):
            ev = {}
        method = explicit_method or str(ev.get("method") or edge_method(edge) or "unknown")
        if "method" not in ev:
            ev["method"] = method
        row = by_key.get(key)
        payload = {
            "edge": {
                "hypernym": parent,
                "hyponym": child,
                "score": round(score, 4),
                "evidence": ev,
            },
            "method": method,
            "max_score": score,
            "source_set": {source},
            "decisions": {decision} if decision else set(),
            "feature_vector": dict(feature_vector or {}),
            "_payload_decision_rank": _decision_rank(decision),
            "_feature_score": score if feature_vector else float("-inf"),
            "_feature_decision_rank": _decision_rank(decision) if feature_vector else -1,
        }
        if row is None:
            by_key[key] = payload
            return
        row["source_set"].add(source)
        if decision:
            row["decisions"].add(decision)
        current_score = float(row.get("max_score", 0.0) or 0.0)
        incoming_rank = _decision_rank(decision)
        replace_payload = (
            score > (current_score + _SCORE_EPS)
            or (abs(score - current_score) <= _SCORE_EPS and incoming_rank > int(row.get("_payload_decision_rank", -1)))
        )
        if replace_payload:
            row["edge"] = payload["edge"]
            row["max_score"] = score
            row["method"] = method
            row["_payload_decision_rank"] = incoming_rank
        else:
            row["edge"]["evidence"] = _merge_llm_evidence(
                dict(row["edge"].get("evidence") or {}),
                ev,
            )
        if feature_vector:
            current_fv = dict(row.get("feature_vector") or {})
            current_fv_score = float(row.get("_feature_score", float("-inf")) or float("-inf"))
            current_fv_rank = int(row.get("_feature_decision_rank", -1))
            current_reject = float(current_fv.get("llm_decision_reject", 0.0) or 0.0) >= 1.0
            incoming_reject = float(feature_vector.get("llm_decision_reject", 0.0) or 0.0) >= 1.0
            should_replace_features = False
            if not current_fv:
                should_replace_features = True
            elif score > (current_fv_score + _SCORE_EPS):
                should_replace_features = True
            elif abs(score - current_fv_score) <= _SCORE_EPS and incoming_rank > current_fv_rank:
                should_replace_features = True
            elif (
                abs(score - current_score) <= _SCORE_EPS
                and incoming_rank >= current_fv_rank
                and current_reject
                and not incoming_reject
            ):
                should_replace_features = True
            if should_replace_features:
                merged_feature_vector = dict(feature_vector)
                if _llm_signal_priority(current_fv) > _llm_signal_priority(merged_feature_vector):
                    merged_feature_vector = _merge_feature_vector(merged_feature_vector, current_fv)
                row["feature_vector"] = merged_feature_vector
                row["_feature_score"] = score
                row["_feature_decision_rank"] = incoming_rank
            else:
                row["feature_vector"] = _merge_feature_vector(current_fv, dict(feature_vector))

    for edge in state.unique_pairs:
        upsert(edge, source="preselector_graph", decision="accepted")

    for log in state.candidate_logs:
        decision = str(log.get("decision", "pending"))
        if (not include_rejected) and decision == "rejected":
            continue
        parent = str(log.get("parent_label", "") or "").strip()
        child = str(log.get("child_label", "") or "").strip()
        if not parent or not child:
            continue
        rejection_reason = str(log.get("rejection_reason") or "").strip().lower()
        if (
            decision == "rejected"
            and rejection_reason not in SELECTOR_RECOVERABLE_REJECTIONS
            and (parent, child) not in by_key
        ):
            continue
        evidence = log.get("evidence", {})
        if isinstance(evidence, list):
            evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
        if not isinstance(evidence, dict):
            evidence = {}
        method = str(log.get("method") or evidence.get("method") or "unknown")
        if "method" not in evidence:
            evidence["method"] = method
        score = float(log.get("final_score", log.get("base_score", 0.0)) or 0.0)
        edge = {
            "hypernym": parent,
            "hyponym": child,
            "score": round(score, 4),
            "evidence": evidence,
        }
        upsert(
            edge,
            source=str(log.get("stage", "candidate_log")),
            decision=decision,
            feature_vector=dict(log.get("feature_vector") or {}),
            explicit_method=method,
        )

    out = []
    for item in by_key.values():
        item["source_set"] = sorted(item["source_set"])
        item["decisions"] = sorted(item["decisions"])
        item.pop("_payload_decision_rank", None)
        item.pop("_feature_score", None)
        item.pop("_feature_decision_rank", None)
        out.append(item)
    return out


def _select_edges(
    ctx: BuildContext,
    pool: list[dict],
    seed_edges: list[dict] | None = None,
) -> tuple[list[dict], dict]:
    if not pool:
        return [], {"pool_size": 0, "selected": 0}
    seed_edges = dedupe_pairs(list(seed_edges or []))
    concept_count = max(1, len(ctx.concept_labels))
    max_edges = int(max(8, round(concept_count * max(0.2, min(1.5, ctx.settings.selector_max_edges_factor)))))
    max_edges = max(max_edges, len(seed_edges))
    max_edges = min(max_edges, len(pool))
    parent_cap = max(2, int(ctx.settings.selector_parent_cap))
    score_floor = float(ctx.settings.selector_score_floor)
    bridge_floor = float(min(score_floor, ctx.settings.selector_min_bridge_score))
    target_lcr = float(ctx.settings.target_largest_component_ratio)
    method_adjust = {item["method"]: _method_adjustment(item["method"]) for item in pool}

    selected: list[dict] = []
    selected_keys: set[tuple[str, str]] = set()
    out_degree: Counter[str] = Counter()
    degree: Counter[str] = Counter()
    adjacency: dict[str, set[str]] = defaultdict(set)

    def add_edge(edge: dict) -> None:
        if edge_key(edge) in selected_keys:
            return
        selected.append(edge)
        key = edge_key(edge)
        selected_keys.add(key)
        p, c = key
        out_degree[p] += 1
        degree[p] += 1
        degree[c] += 1
        adjacency[p].add(c)

    seed_keys = {edge_key(edge) for edge in seed_edges}
    for edge in seed_edges:
        add_edge(edge)
    for edge in select_backbone_seed_edges(ctx, pool, seed_edges):
        if edge_key(edge) in selected_keys:
            continue
        parent = edge["hypernym"]
        child = edge["hyponym"]
        if _would_create_cycle(adjacency, parent, child):
            continue
        add_edge(edge)
        seed_keys.add(edge_key(edge))

    # Pass 1: quality-first with connectivity-aware utility.
    while len(selected) < max_edges:
        comp_idx, _comp_map = _component_index(selected, ctx.concept_labels)
        best = None
        best_u = -10.0
        for item in pool:
            edge = item["edge"]
            key = edge_key(edge)
            if key in selected_keys:
                continue
            if _repair_gate_rejection(ctx, item):
                continue
            parent = edge["hypernym"]
            child = edge["hyponym"]
            score = float(edge.get("score", 0.0) or 0.0)
            if score <= 0.0:
                continue
            if is_low_quality_label(parent) or is_low_quality_label(child):
                continue
            if _has_hard_concept_flags(parent) or _has_hard_concept_flags(child):
                continue
            if parent_validity_score(parent, ctx.concept_doc_freq) < 0.40:
                continue
            cross_component = comp_idx.get(parent, -1) != comp_idx.get(child, -1)
            if not allow_cross_family_edge(
                ctx,
                parent,
                child,
                method=item["method"],
                score=score,
                features=item.get("feature_vector") or {},
            ):
                continue
            floor = bridge_floor if cross_component else score_floor
            if score < floor:
                continue
            if out_degree[parent] >= parent_cap and not cross_component:
                continue
            if _would_create_cycle(adjacency, parent, child):
                continue
            utility = score
            utility += method_adjust.get(item["method"], 0.0)
            utility += _ranker_bonus(ctx, item)
            if cross_component:
                utility += float(ctx.settings.selector_connectivity_bonus)
            if degree[parent] == 0 or degree[child] == 0:
                utility += float(ctx.settings.selector_orphan_bonus)
            utility = assembly_utility(
                ctx,
                edge,
                base_utility=utility,
                cross_component=cross_component,
                parent_degree=out_degree[parent],
            )
            if "rejected" in item.get("decisions", []):
                utility -= 0.01
            if utility > best_u:
                best = edge
                best_u = utility
        if best is None:
            break
        best_item = next(item for item in pool if item["edge"] is best)
        _mark_low_trust_repair(ctx, best_item)
        add_edge(best)

    # Pass 2: explicit connectivity lift if LCR is still below target.
    while len(selected) < max_edges:
        lcr = largest_component_ratio_from_pairs(selected, ctx.concept_labels)
        if lcr >= target_lcr:
            break
        comp_idx, comp_map = _component_index(selected, ctx.concept_labels)
        largest_id = -1
        largest_size = -1
        for cid, comp in comp_map.items():
            if len(comp) > largest_size:
                largest_size = len(comp)
                largest_id = cid
        best = None
        best_u = -10.0
        for item in pool:
            edge = item["edge"]
            key = edge_key(edge)
            if key in selected_keys:
                continue
            if _repair_gate_rejection(ctx, item):
                continue
            parent = edge["hypernym"]
            child = edge["hyponym"]
            score = float(edge.get("score", 0.0) or 0.0)
            if score < bridge_floor:
                continue
            if is_low_quality_label(parent) or is_low_quality_label(child):
                continue
            if _has_hard_concept_flags(parent) or _has_hard_concept_flags(child):
                continue
            if parent_validity_score(parent, ctx.concept_doc_freq) < 0.38:
                continue
            if not allow_cross_family_edge(
                ctx,
                parent,
                child,
                method=item["method"],
                score=score,
                features=item.get("feature_vector") or {},
            ):
                continue
            pi = comp_idx.get(parent, -1)
            ci = comp_idx.get(child, -1)
            if pi == ci:
                continue
            touches_largest = int(pi == largest_id or ci == largest_id)
            if not touches_largest:
                continue
            if out_degree[parent] >= (parent_cap + 2):
                continue
            if _would_create_cycle(adjacency, parent, child):
                continue
            utility = score + (1.25 * float(ctx.settings.selector_connectivity_bonus))
            utility += method_adjust.get(item["method"], 0.0)
            utility += _ranker_bonus(ctx, item)
            utility = assembly_utility(
                ctx,
                edge,
                base_utility=utility,
                cross_component=True,
                parent_degree=out_degree[parent],
            )
            if utility > best_u:
                best = edge
                best_u = utility
        if best is None:
            break
        best_item = next(item for item in pool if item["edge"] is best)
        _mark_low_trust_repair(ctx, best_item)
        add_edge(best)

    selected = dedupe_pairs(selected)
    selected = remove_cycles(selected)
    protected_raw = connectivity_critical_edge_keys(selected, ctx.concept_labels, ctx.concept_doc_freq)
    protected = cap_protected_edge_keys_by_parent(
        selected,
        protected_raw,
        ctx.concept_doc_freq,
        max_per_parent=max(1, ctx.settings.hubness_protected_max_per_parent),
    )
    protected |= seed_keys
    selected = limit_parent_hubness(
        selected,
        ctx.concept_doc_freq,
        max_children_per_parent=max(parent_cap, ctx.settings.max_children_per_parent),
        protected_edge_keys=protected,
    )
    selected = collapse_bidirectional_pairs(selected, ctx.concept_doc_freq)

    stats = {
        "pool_size": len(pool),
        "selected": len(selected),
        "max_edges": max_edges,
        "score_floor": round(score_floor, 4),
        "bridge_floor": round(bridge_floor, 4),
        "target_lcr": round(target_lcr, 4),
        "final_lcr": round(largest_component_ratio_from_pairs(selected, ctx.concept_labels), 4),
        "seed_edges": len(seed_edges),
        "method_mix": dict(Counter(edge_method(e) for e in selected)),
    }
    return selected, stats


def _selector_logs(
    ctx: BuildContext,
    pool: list[dict],
    selected_keys: set[tuple[str, str]],
    score_floor: float,
) -> list[dict]:
    logs: list[dict] = []
    for item in pool:
        edge = item["edge"]
        key = edge_key(edge)
        parent = edge["hypernym"]
        child = edge["hyponym"]
        parent_obj = ctx.concept_map.get(parent)
        child_obj = ctx.concept_map.get(child)
        score = float(edge.get("score", 0.0) or 0.0)
        decision = "accepted" if key in selected_keys else "rejected"
        rejection = None
        if decision == "rejected":
            rejection = _repair_gate_rejection(ctx, item)
            if rejection is None:
                rejection = "selector_score_below_floor" if score < score_floor else "selector_not_chosen"
        uncertainty = 1.0 - abs((2.0 * score) - 1.0)
        logs.append(
            {
                "taxonomy_version_id": ctx.taxonomy_version_id,
                "collection_id": ctx.collection_id,
                "parent_concept_id": str(parent_obj.id) if parent_obj else None,
                "child_concept_id": str(child_obj.id) if child_obj else None,
                "parent_label": parent,
                "child_label": child,
                "lang": _infer_lang(ctx, parent, child),
                "method": item.get("method", "unknown"),
                "stage": "selector_final",
                "base_score": score,
                "ranker_score": None,
                "evidence_score": None,
                "final_score": score,
                "decision": decision,
                "risk_score": max(0.0, min(1.0, uncertainty + (0.10 if rejection else 0.0))),
                "rejection_reason": rejection,
                "feature_vector": dict(item.get("feature_vector") or {}),
                "evidence": edge.get("evidence", {}),
                "min_score": score_floor,
            }
        )
    return logs


def apply_global_edge_selector(ctx: BuildContext, state: BuildState) -> dict:
    pool = _collect_candidate_pool(ctx, state)
    if not pool:
        state.selector_stats = {"enabled": True, "pool_size": 0, "selected": len(state.unique_pairs)}
        return state.selector_stats

    baseline = dedupe_pairs(list(state.unique_pairs))
    baseline_lcr = largest_component_ratio_from_pairs(baseline, ctx.concept_labels)
    baseline_coverage = coverage_from_pairs(baseline, ctx.concept_labels)
    selected, stats = _select_edges(ctx, pool, seed_edges=baseline)
    if not selected:
        state.selector_stats = {
            "enabled": True,
            "pool_size": len(pool),
            "selected": len(state.unique_pairs),
            "fallback": True,
        }
        return state.selector_stats

    selected_lcr = largest_component_ratio_from_pairs(selected, ctx.concept_labels)
    selected_coverage = coverage_from_pairs(selected, ctx.concept_labels)
    if (
        selected_lcr + _SCORE_EPS < baseline_lcr
        or selected_coverage + _SCORE_EPS < baseline_coverage
        or len(selected) < len(baseline)
    ):
        state.selector_stats = {
            "enabled": True,
            "pool_size": len(pool),
            "selected": len(baseline),
            "fallback": True,
            "reason": "non_monotonic_regression",
            "baseline_lcr": round(baseline_lcr, 4),
            "final_lcr": round(baseline_lcr, 4),
            "baseline_coverage": round(baseline_coverage, 4),
            "final_coverage": round(baseline_coverage, 4),
        }
        return state.selector_stats

    selected_keys = {edge_key(e) for e in selected}
    selector_logs = _selector_logs(
        ctx,
        pool,
        selected_keys=selected_keys,
        score_floor=float(ctx.settings.selector_score_floor),
    )
    state.candidate_logs.extend(selector_logs)
    state.unique_pairs = selected
    state.selector_stats = {
        "enabled": True,
        "fallback": False,
        "baseline_lcr": round(baseline_lcr, 4),
        "baseline_coverage": round(baseline_coverage, 4),
        "final_coverage": round(selected_coverage, 4),
        **stats,
    }
    return state.selector_stats
