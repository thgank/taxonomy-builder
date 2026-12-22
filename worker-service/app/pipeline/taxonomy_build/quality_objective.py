from __future__ import annotations

from collections import Counter, defaultdict

from app.pipeline.term_extraction_cleaning import concept_quality_flags
from app.pipeline.taxonomy_build.graph_metrics import (
    components_with_nodes,
    coverage_from_pairs,
    largest_component_ratio_from_pairs,
)
from app.pipeline.taxonomy_build.stage_c_types import (
    StageCCandidate,
    StageCGraphState,
    StageCObjectiveBreakdown,
)

LOW_TRUST_METHODS = {
    "component_anchor_bridge",
    "connectivity_repair_fallback",
    "component_bridge",
    "orphan_safe_link",
}


def candidate_from_pool_item(item: dict) -> StageCCandidate | None:
    edge = item.get("edge") or {}
    parent = str(edge.get("hypernym", "") or "").strip()
    child = str(edge.get("hyponym", "") or "").strip()
    if not parent or not child:
        return None
    evidence = edge.get("evidence") or {}
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        evidence = {}
    method = str(item.get("method") or evidence.get("method") or "unknown")
    return StageCCandidate(
        parent=parent,
        child=child,
        score=float(edge.get("score", 0.0) or 0.0),
        method=method,
        edge=edge,
        feature_vector=dict(item.get("feature_vector") or {}),
        evidence=dict(evidence),
        decisions=tuple(str(v) for v in item.get("decisions", ()) or ()),
        source_set=tuple(str(v) for v in item.get("source_set", ()) or ()),
    )


def annotate_pool_with_objective(ctx, pool: list[dict], current_edges: list[dict]) -> list[StageCCandidate]:
    graph = graph_state(current_edges, list(getattr(ctx, "concept_labels", ())))
    out: list[StageCCandidate] = []
    for item in pool:
        candidate = candidate_from_pool_item(item)
        if candidate is None:
            continue
        objective = evaluate_candidate(ctx, graph, candidate)
        item.setdefault("feature_vector", {}).update(objective.as_feature_vector())
        evidence = item.get("edge", {}).get("evidence")
        if isinstance(evidence, dict):
            evidence.setdefault("stage_c", {}).update(objective.as_feature_vector())
        out.append(candidate)
    return out


def graph_state(edges: list[dict], nodes: list[str]) -> StageCGraphState:
    coverage = coverage_from_pairs(edges, nodes)
    lcr = largest_component_ratio_from_pairs(edges, nodes)
    generic = _generic_edge_ratio(edges)
    low_trust = _low_trust_ratio(edges)
    return StageCGraphState(
        edges=tuple(edges),
        nodes=tuple(nodes),
        coverage=coverage,
        largest_component_ratio=lcr,
        fragmentation_index=max(0.0, 1.0 - lcr),
        generic_edge_ratio=generic,
        low_trust_repair_ratio=low_trust,
        hubness=_hubness(edges),
    )


def evaluate_candidate(ctx, graph: StageCGraphState, candidate: StageCCandidate) -> StageCObjectiveBreakdown:
    if _would_create_cycle(list(graph.edges), candidate.parent, candidate.child):
        return StageCObjectiveBreakdown(
            objective_delta=-1.0,
            coverage_delta=0.0,
            lcr_delta=0.0,
            fragmentation_delta=0.0,
            depth_bonus=0.0,
            confidence_bonus=0.0,
            generic_penalty=0.0,
            repair_penalty=0.0,
            hubness_penalty=0.0,
            cycle_penalty=1.0,
            selection_reason="blocked_by_cycle",
        )
    new_edges = list(graph.edges) + [candidate.edge]
    new_graph = graph_state(new_edges, list(graph.nodes))
    coverage_delta = new_graph.coverage - graph.coverage
    lcr_delta = new_graph.largest_component_ratio - graph.largest_component_ratio
    fragmentation_delta = graph.fragmentation_index - new_graph.fragmentation_index
    generic_penalty = _generic_penalty(ctx, candidate, new_graph)
    repair_penalty = _repair_penalty(ctx, candidate, new_graph)
    hubness_penalty = max(0.0, new_graph.hubness - _target_hubness(ctx)) * 0.015
    depth_bonus = _depth_bonus(list(graph.edges), candidate)
    confidence_bonus = _confidence_bonus(candidate)
    objective = (
        (1.20 * coverage_delta)
        + (1.35 * lcr_delta)
        + (0.80 * fragmentation_delta)
        + depth_bonus
        + confidence_bonus
        - generic_penalty
        - repair_penalty
        - hubness_penalty
    )
    reason = "positive_delta" if objective > 0 else "non_positive_delta"
    if generic_penalty > 0.0:
        reason = "generic_penalized"
    if repair_penalty > 0.0:
        reason = "repair_penalized"
    if lcr_delta > 0.0:
        reason = "connectivity_gain"
    if depth_bonus > 0.0:
        reason = "depth_gain"
    return StageCObjectiveBreakdown(
        objective_delta=objective,
        coverage_delta=coverage_delta,
        lcr_delta=lcr_delta,
        fragmentation_delta=fragmentation_delta,
        depth_bonus=depth_bonus,
        confidence_bonus=confidence_bonus,
        generic_penalty=generic_penalty,
        repair_penalty=repair_penalty,
        hubness_penalty=hubness_penalty,
        cycle_penalty=0.0,
        selection_reason=reason,
    )


def generic_edge_ratio(edges: list[dict]) -> float:
    return _generic_edge_ratio(edges)


def low_trust_repair_ratio(edges: list[dict]) -> float:
    return _low_trust_ratio(edges)


def is_generic_parent(label: str) -> bool:
    flags = concept_quality_flags(label)
    return "weak_single_anchor" in flags and not (flags - {"weak_single_anchor"})


def _generic_edge_ratio(edges: list[dict]) -> float:
    if not edges:
        return 0.0
    return sum(1 for edge in edges if is_generic_parent(str(edge.get("hypernym", "") or ""))) / len(edges)


def _low_trust_ratio(edges: list[dict]) -> float:
    if not edges:
        return 0.0
    count = 0
    for edge in edges:
        method = _edge_method(edge)
        evidence = edge.get("evidence") or {}
        if isinstance(evidence, list):
            evidence_items = [item for item in evidence if isinstance(item, dict)]
        elif isinstance(evidence, dict):
            evidence_items = [evidence]
        else:
            evidence_items = []
        if method in LOW_TRUST_METHODS or any(bool(item.get("low_trust_repair")) for item in evidence_items):
            count += 1
    return count / len(edges)


def _generic_penalty(ctx, candidate: StageCCandidate, graph: StageCGraphState) -> float:
    target = float(getattr(ctx.settings, "stage_c_generic_edge_ratio_target", 0.30))
    if not is_generic_parent(candidate.parent):
        return 0.0
    over_target = max(0.0, graph.generic_edge_ratio - target)
    return 0.025 + (0.40 * over_target)


def _repair_penalty(ctx, candidate: StageCCandidate, graph: StageCGraphState) -> float:
    if candidate.method.lower() not in LOW_TRUST_METHODS:
        return 0.0
    target = float(getattr(ctx.settings, "stage_c_low_trust_ratio_target", 0.08))
    over_target = max(0.0, graph.low_trust_repair_ratio - target)
    accepted_by_llm = float(candidate.feature_vector.get("llm_decision_accept", 0.0) or 0.0) >= 1.0
    base = 0.02 if accepted_by_llm else 0.09
    return base + (0.35 * over_target)


def _confidence_bonus(candidate: StageCCandidate) -> float:
    ranker = float(candidate.feature_vector.get("ranker_score", 0.0) or 0.0)
    llm_accept = float(candidate.feature_vector.get("llm_decision_accept", 0.0) or 0.0)
    return (0.08 * max(0.0, candidate.score - 0.60)) + (0.08 * max(0.0, ranker - 0.60)) + (0.06 * llm_accept)


def _depth_bonus(edges: list[dict], candidate: StageCCandidate) -> float:
    parent_depth = _node_depths(edges).get(candidate.parent, 0)
    if parent_depth <= 0:
        return 0.0
    return min(0.08, 0.025 * parent_depth)


def _target_hubness(ctx) -> float:
    return float(getattr(ctx.settings, "quality_thresholds", {}).get("max_hubness", 6.0))


def _hubness(edges: list[dict]) -> float:
    if not edges:
        return 0.0
    out = Counter(str(edge.get("hypernym", "") or "") for edge in edges)
    return float(max(out.values()) if out else 0)


def _edge_method(edge: dict) -> str:
    evidence = edge.get("evidence") or {}
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        evidence = {}
    return str(evidence.get("method") or edge.get("method") or "").strip().lower()


def _node_depths(edges: list[dict]) -> dict[str, int]:
    children: dict[str, set[str]] = defaultdict(set)
    parents: set[str] = set()
    child_nodes: set[str] = set()
    for edge in edges:
        parent = str(edge.get("hypernym", "") or "")
        child = str(edge.get("hyponym", "") or "")
        if not parent or not child:
            continue
        children[parent].add(child)
        parents.add(parent)
        child_nodes.add(child)
    roots = list(parents - child_nodes) or list(parents)
    depths: dict[str, int] = {}
    for root in roots:
        stack = [(root, 0)]
        while stack:
            node, depth = stack.pop()
            if node in depths and depths[node] <= depth:
                continue
            depths[node] = depth
            for child in children.get(node, set()):
                stack.append((child, depth + 1))
    return depths


def _would_create_cycle(edges: list[dict], parent: str, child: str) -> bool:
    if parent == child:
        return True
    adjacency: dict[str, set[str]] = defaultdict(set)
    for edge in edges:
        adjacency[str(edge.get("hypernym", "") or "")].add(str(edge.get("hyponym", "") or ""))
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
