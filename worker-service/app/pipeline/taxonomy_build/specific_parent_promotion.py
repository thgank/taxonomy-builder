from __future__ import annotations

from app.pipeline.taxonomy_build.assembly_constraints import allow_cross_family_edge
from app.pipeline.taxonomy_build.graph_metrics import (
    coverage_from_pairs,
    edge_key,
    largest_component_ratio_from_pairs,
)
from app.pipeline.taxonomy_build.quality_objective import is_generic_parent
from app.pipeline.taxonomy_build.stage_c_types import StageCCandidate


def promote_specific_parents(ctx, edges: list[dict], candidates: list[StageCCandidate]) -> tuple[list[dict], dict]:
    if not bool(getattr(ctx.settings, "stage_c_specific_parent_promotion_enabled", True)):
        return edges, {"promoted": 0}
    by_child: dict[str, list[StageCCandidate]] = {}
    for candidate in candidates:
        if is_generic_parent(candidate.parent):
            continue
        by_child.setdefault(candidate.child, []).append(candidate)
    current = list(edges)
    nodes = list(getattr(ctx, "concept_labels", ()))
    promoted = 0
    examples: list[dict] = []
    for idx, edge in list(enumerate(current)):
        old_parent = str(edge.get("hypernym", "") or "")
        child = str(edge.get("hyponym", "") or "")
        if not is_generic_parent(old_parent):
            continue
        old_llm_accept = _llm_accept(edge.get("evidence", {}))
        alternatives = sorted(
            by_child.get(child, ()),
            key=lambda candidate: (
                float(candidate.feature_vector.get("ranker_score", 0.0) or 0.0),
                candidate.score,
                float(candidate.feature_vector.get("lexical_similarity", 0.0) or 0.0),
            ),
            reverse=True,
        )
        for candidate in alternatives:
            if candidate.parent == old_parent:
                continue
            if candidate.score < float(getattr(ctx.settings, "stage_c_min_edge_score", 0.58)):
                continue
            ranker = candidate.feature_vector.get("ranker_score")
            if ranker is not None and float(ranker or 0.0) < float(getattr(ctx.settings, "stage_c_min_ranker_score", 0.60)):
                continue
            if old_llm_accept and float(candidate.feature_vector.get("llm_decision_accept", 0.0) or 0.0) < 1.0:
                continue
            if not allow_cross_family_edge(
                ctx,
                candidate.parent,
                candidate.child,
                method=candidate.method,
                score=candidate.score,
                features=candidate.feature_vector,
                ranker_score=float(ranker) if ranker is not None else None,
            ):
                continue
            replacement = dict(candidate.edge)
            replacement["evidence"] = _with_promotion_evidence(
                replacement.get("evidence", {}),
                old_parent=old_parent,
                reason="specific_parent_promotion",
            )
            proposed = list(current)
            proposed[idx] = replacement
            if _would_create_cycle(proposed):
                continue
            if coverage_from_pairs(proposed, nodes) + 1e-6 < coverage_from_pairs(current, nodes):
                continue
            if largest_component_ratio_from_pairs(proposed, nodes) + 1e-6 < largest_component_ratio_from_pairs(current, nodes):
                continue
            current = proposed
            promoted += 1
            examples.append({"child": child, "from": old_parent, "to": candidate.parent})
            break
    return current, {"promoted": promoted, "examples": examples[:10]}


def _with_promotion_evidence(evidence, *, old_parent: str, reason: str):
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        evidence = {}
    out = dict(evidence)
    out["stage_c_promotion"] = {"old_parent": old_parent, "reason": reason}
    return out


def _llm_accept(evidence) -> bool:
    if isinstance(evidence, list):
        items = [item for item in evidence if isinstance(item, dict)]
    elif isinstance(evidence, dict):
        items = [evidence]
    else:
        items = []
    for item in items:
        llm = item.get("llm")
        if isinstance(llm, dict) and str(llm.get("decision") or "").lower() == "accept":
            return True
    return False


def _would_create_cycle(edges: list[dict]) -> bool:
    adjacency: dict[str, set[str]] = {}
    for edge in edges:
        parent = str(edge.get("hypernym", "") or "")
        child = str(edge.get("hyponym", "") or "")
        adjacency.setdefault(parent, set()).add(child)
    for start in list(adjacency):
        stack = list(adjacency.get(start, set()))
        seen: set[str] = set()
        while stack:
            node = stack.pop()
            if node == start:
                return True
            if node in seen:
                continue
            seen.add(node)
            stack.extend(adjacency.get(node, set()) - seen)
    return False
