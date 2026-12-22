from __future__ import annotations

import json
import time
from typing import Any

from app.config import config
from app.logger import get_logger
from app.pipeline.taxonomy_build.graph_metrics import components_with_nodes
from app.pipeline.taxonomy_build.llm_edge_judge import build_judge_payload, judge_edge
from app.pipeline.taxonomy_build.stage_c_types import StageCCandidate

log = get_logger(__name__)


def plan_cluster_edges(
    ctx,
    clusters: dict[str, list[StageCCandidate]],
    baseline_edges: list[dict] | None = None,
) -> list[dict]:
    if not bool(getattr(ctx.settings, "stage_c_llm_cluster_planner_enabled", False)):
        return []
    if not bool(getattr(ctx.settings, "llm_edge_judge_enabled", False)):
        return []
    client = getattr(ctx, "llm_cluster_planner_client", None) or _default_cluster_planner_client
    if client is None:
        return []
    budget = max(0, int(getattr(ctx.settings, "stage_c_llm_repair_budget", 8)))
    if budget <= 0:
        return []
    existing_edges = _edge_keys(baseline_edges or [])
    out: list[dict] = []
    max_units = max(1, int(getattr(ctx.settings, "stage_c_llm_planner_max_units", 3) or 3))
    max_terms_per_request = max(
        4,
        int(getattr(ctx.settings, "stage_c_llm_planner_terms_per_request", 16) or 16),
    )
    max_components_per_request = max(
        1,
        int(getattr(ctx.settings, "stage_c_llm_planner_components_per_request", 6) or 6),
    )
    max_existing_edges_per_request = max(
        0,
        int(getattr(ctx.settings, "stage_c_llm_planner_existing_edges_per_request", 40)),
    )
    max_batches = max(
        1,
        int(getattr(ctx.settings, "stage_c_llm_planner_max_batches", 6) or 6),
    )
    timeout_seconds = max(
        1.0,
        float(getattr(ctx.settings, "stage_c_llm_planner_timeout_seconds", config.stage_c_llm_planner_timeout_seconds) or config.stage_c_llm_planner_timeout_seconds),
    )
    planning_units = _planning_units(ctx, clusters, baseline_edges or [], limit=min(budget, max_units))
    batch_count = 0
    for cluster, candidates, terms in planning_units:
        if len(terms) < 2:
            continue
        batches = _planner_batches(
            baseline_edges or [],
            terms,
            max_terms=max_terms_per_request,
            max_components=max_components_per_request,
            max_existing_edges=max_existing_edges_per_request,
        )
        for batch_index, batch in enumerate(batches, start=1):
            if batch_count >= max_batches:
                break
            batch_count += 1
            payload = _planner_payload(
                cluster=cluster,
                batch_index=batch_index,
                batch_total=len(batches),
                terms=batch["terms"],
                existing_edges=batch["existing_edges"],
                components=batch["components"],
                timeout_seconds=timeout_seconds,
            )
            payload_chars = len(json.dumps(payload, ensure_ascii=False))
            started = time.perf_counter()
            log.info(
                "Stage C LLM cluster planner request cluster=%s batch=%d/%d terms=%d components=%d existing_edges=%d payload_chars=%d timeout=%.1fs",
                cluster,
                batch_index,
                len(batches),
                len(payload["terms"]),
                len(payload["components"]),
                len(payload["existing_edges"]),
                payload_chars,
                timeout_seconds,
            )
            try:
                response = client(payload)
            except Exception as exc:
                duration_ms = int((time.perf_counter() - started) * 1000)
                log.warning(
                    "Stage C LLM cluster planner skipped cluster=%s batch=%d/%d after %dms: %s",
                    cluster,
                    batch_index,
                    len(batches),
                    duration_ms,
                    exc,
                )
                continue
            duration_ms = int((time.perf_counter() - started) * 1000)
            planned = parse_cluster_plan(
                response,
                allowed_terms=set(batch["terms"]),
                existing_edges=existing_edges,
                strict_contract=True,
            )
            accepted_before = len(out)
            for edge in planned:
                key = (edge["hypernym"], edge["hyponym"])
                if key in existing_edges:
                    continue
                if not _validate_planned_edge(ctx, edge):
                    continue
                existing_edges.add(key)
                out.append(edge)
            log.info(
                "Stage C LLM cluster planner response cluster=%s batch=%d/%d duration_ms=%d planned=%d accepted=%d",
                cluster,
                batch_index,
                len(batches),
                duration_ms,
                len(planned),
                len(out) - accepted_before,
            )
            if len(out) >= budget:
                break
        if len(out) >= budget or batch_count >= max_batches:
            break
    return out[:budget]


def _planner_payload(
    *,
    cluster: str,
    batch_index: int,
    batch_total: int,
    terms: list[str],
    existing_edges: list[dict[str, str]],
    components: list[list[str]],
    timeout_seconds: float,
) -> dict[str, Any]:
    return {
        "cluster": cluster,
        "batch_index": batch_index,
        "batch_total": batch_total,
        "terms": terms,
        "existing_edges": existing_edges,
        "components": components,
        "timeout_seconds": timeout_seconds,
        "instruction": (
            "Return JSON object with key 'edges'. Each edge must contain parent, child, "
            "confidence, and reason. Only propose new is-a taxonomy edges that are not "
            "already in existing_edges. Prefer edges that connect disconnected components "
            "or add useful depth below an existing generic/root parent."
        ),
    }


def parse_cluster_plan(
    payload,
    *,
    allowed_terms: set[str],
    existing_edges: set[tuple[str, str]] | None = None,
    strict_contract: bool = False,
) -> list[dict]:
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError:
            return []
    if not isinstance(payload, dict):
        return []
    rows = payload.get("edges")
    if not isinstance(rows, list):
        return []
    out: list[dict] = []
    normalized_allowed = {term.strip().lower(): term for term in allowed_terms}
    normalized_existing = {
        (parent.strip().lower(), child.strip().lower())
        for parent, child in (existing_edges or set())
    }
    for row in rows:
        if not isinstance(row, dict):
            continue
        parent_raw = str(row.get("parent") or "").strip().lower()
        child_raw = str(row.get("child") or "").strip().lower()
        parent = normalized_allowed.get(parent_raw)
        child = normalized_allowed.get(child_raw)
        if not parent or not child or parent == child:
            continue
        if (parent_raw, child_raw) in normalized_existing:
            continue
        if strict_contract and not _strict_contract_accepts(row):
            continue
        try:
            confidence = max(0.0, min(1.0, float(row.get("confidence", 0.0) or 0.0)))
        except (TypeError, ValueError):
            confidence = 0.0
        if confidence < 0.60:
            continue
        out.append(
            {
                "hypernym": parent,
                "hyponym": child,
                "score": round(confidence, 4),
                "evidence": {
                    "method": "llm_cluster_plan",
                    "llm_cluster_plan": {
                        "confidence": round(confidence, 4),
                        "reason": str(row.get("reason") or "")[:500],
                        "relation": str(row.get("relation") or "unknown").strip().lower(),
                        "parent_is_broader_class": bool(row.get("parent_is_broader_class")),
                        "child_is_subtype": bool(row.get("child_is_subtype")),
                    },
                },
            }
        )
    return out


def _strict_contract_accepts(row: dict) -> bool:
    relation = str(row.get("relation") or "").strip().lower()
    if relation not in {"is_a", "subtype", "type_of", "narrower_concept"}:
        return False
    if row.get("parent_is_broader_class") is not True:
        return False
    if row.get("child_is_subtype") is not True:
        return False
    rejection = str(row.get("rejection_category") or "").strip().lower()
    if rejection and rejection not in {"none", "not_applicable"}:
        return False
    return True


def _validate_planned_edge(ctx, edge: dict) -> bool:
    if not bool(getattr(ctx.settings, "stage_c_llm_validate_planned_edges_enabled", True)):
        _mark_validation(edge, decision="skipped", confidence=0.0, relation="unknown", reason="disabled")
        return True
    confidence = float(edge.get("score", 0.0) or 0.0)
    features = {
        "method": "llm_cluster_plan",
        "base_score": confidence,
        "semantic_similarity": confidence,
        "lexical_similarity": 0.0,
        "cooccurrence_support": 0.0,
        "lang": getattr(ctx, "dominant_lang", "en") or "en",
    }
    try:
        judgment = judge_edge(build_judge_payload(ctx, edge, features))
    except Exception as exc:
        log.warning(
            "Stage C LLM planned edge validation failed for %s -> %s: %s",
            edge.get("hypernym"),
            edge.get("hyponym"),
            exc,
        )
        return False
    if judgment is None:
        _mark_validation(edge, decision="unavailable", confidence=0.0, relation="unknown", reason="no_judgment")
        return False
    _mark_validation(
        edge,
        decision=judgment.decision,
        confidence=float(judgment.confidence or 0.0),
        relation=judgment.relation,
        reason=judgment.reason,
        rejection_category=judgment.rejection_category,
    )
    return (
        judgment.decision == "accept"
        and judgment.relation == "is_a"
        and float(judgment.confidence or 0.0) >= float(getattr(ctx.settings, "stage_c_llm_validate_min_confidence", 0.80))
    )


def _mark_validation(
    edge: dict,
    *,
    decision: str,
    confidence: float,
    relation: str,
    reason: str,
    rejection_category: str = "unknown",
) -> None:
    evidence = edge.setdefault("evidence", {})
    if not isinstance(evidence, dict):
        evidence = {}
        edge["evidence"] = evidence
    evidence["llm_cluster_validation"] = {
        "decision": decision,
        "confidence": round(max(0.0, min(1.0, confidence)), 4),
        "relation": relation,
        "reason": str(reason or "")[:500],
        "rejection_category": rejection_category,
    }


def _planning_units(
    ctx,
    clusters: dict[str, list[StageCCandidate]],
    baseline_edges: list[dict],
    *,
    limit: int,
) -> list[tuple[str, list[StageCCandidate], list[str]]]:
    units: list[tuple[str, list[StageCCandidate], list[str]]] = []
    if baseline_edges:
        global_terms = _global_component_terms(ctx, baseline_edges, max_terms=30)
        if len(global_terms) >= 2:
            units.append(("__global_components__", [], global_terms))
    for cluster, candidates in _top_clusters(clusters, limit=limit):
        terms = _cluster_terms(ctx, cluster, candidates)
        units.append((cluster, candidates, terms))
    return units[: max(1, limit)]


def _global_component_terms(ctx, baseline_edges: list[dict], *, max_terms: int) -> list[str]:
    nodes = list(getattr(ctx, "concept_labels", ()))
    doc_freq = getattr(ctx, "concept_doc_freq", {}) or {}
    concept_scores = getattr(ctx, "concept_scores", {}) or {}
    comps = components_with_nodes(baseline_edges, nodes)
    comps.sort(key=lambda comp: (len(comp), max((doc_freq.get(label, 0) for label in comp), default=0)), reverse=True)
    selected: list[str] = []
    seen: set[str] = set()
    for comp in comps[:8]:
        ranked = sorted(
            comp,
            key=lambda label: (
                -int(doc_freq.get(label, 0) or 0),
                -float(concept_scores.get(label, 0.0) or 0.0),
                str(label),
            ),
        )
        quota = 4 if len(comp) > 1 else 1
        for label in ranked[:quota]:
            if label in seen:
                continue
            seen.add(label)
            selected.append(label)
            if len(selected) >= max_terms:
                return selected
    return selected


def _edge_keys(edges: list[dict]) -> set[tuple[str, str]]:
    return {
        (str(edge.get("hypernym", "") or ""), str(edge.get("hyponym", "") or ""))
        for edge in edges
        if edge.get("hypernym") and edge.get("hyponym")
    }


def _existing_edges_for_terms(edges: list[dict], terms: list[str]) -> list[dict[str, str]]:
    allowed = set(terms)
    out: list[dict[str, str]] = []
    for edge in edges:
        parent = str(edge.get("hypernym", "") or "")
        child = str(edge.get("hyponym", "") or "")
        if parent in allowed and child in allowed:
            out.append({"parent": parent, "child": child})
    return out[:80]


def _components_for_terms(edges: list[dict], terms: list[str]) -> list[list[str]]:
    allowed = set(terms)
    comps = components_with_nodes(edges, terms)
    out: list[list[str]] = []
    for comp in sorted(comps, key=len, reverse=True):
        trimmed = sorted(comp & allowed)
        if trimmed:
            out.append(trimmed[:12])
    return out[:12]


def _planner_batches(
    edges: list[dict],
    terms: list[str],
    *,
    max_terms: int,
    max_components: int,
    max_existing_edges: int,
) -> list[dict[str, Any]]:
    unique_terms = list(dict.fromkeys(str(term) for term in terms if str(term).strip()))
    if len(unique_terms) < 2:
        return []

    def _batch(batch_terms: list[str]) -> dict[str, Any]:
        clipped_terms = list(dict.fromkeys(batch_terms))[:max_terms]
        return {
            "terms": clipped_terms,
            "existing_edges": _existing_edges_for_terms(edges, clipped_terms)[:max_existing_edges],
            "components": _components_for_terms(edges, clipped_terms)[:max_components],
        }

    if len(unique_terms) <= max_terms:
        return [_batch(unique_terms)]

    anchor_count = min(4, max(1, max_terms // 4))
    anchors = unique_terms[:anchor_count]
    rest = [term for term in unique_terms if term not in set(anchors)]
    chunk_size = max(1, max_terms - len(anchors))
    batches: list[dict[str, Any]] = []
    for start in range(0, len(rest), chunk_size):
        batch_terms = anchors + rest[start:start + chunk_size]
        if len(batch_terms) >= 2:
            batches.append(_batch(batch_terms))
    return batches


def llm_edges_to_pool_items(edges: list[dict]) -> list[dict]:
    out: list[dict] = []
    for edge in edges:
        evidence = edge.get("evidence") if isinstance(edge.get("evidence"), dict) else {}
        llm = evidence.get("llm_cluster_plan") if isinstance(evidence.get("llm_cluster_plan"), dict) else {}
        confidence = float(edge.get("score", llm.get("confidence", 0.0)) or 0.0)
        validation = evidence.get("llm_cluster_validation") if isinstance(evidence.get("llm_cluster_validation"), dict) else {}
        validated = validation.get("decision") == "accept" and validation.get("relation") == "is_a"
        out.append(
            {
                "edge": edge,
                "method": "llm_cluster_plan",
                "final_score": confidence,
                "min_score": 0.60,
                "decision": "accepted",
                "source_set": ("stage_c_llm_cluster_plan",),
                "feature_vector": {
                    "method": "llm_cluster_plan",
                    "semantic_similarity": confidence,
                    "lexical_similarity": 0.0,
                    "cooccurrence_support": 0.0,
                    "llm_decision_accept": 1.0,
                    "llm_confidence": confidence,
                    "stage_c_llm_cluster_plan": 1.0,
                    "stage_c_llm_validated": 1.0 if validated else 0.0,
                    "stage_c_llm_validation_confidence": float(validation.get("confidence", 0.0) or 0.0),
                },
            }
        )
    return out


def _top_clusters(clusters: dict[str, list[StageCCandidate]], *, limit: int) -> list[tuple[str, list[StageCCandidate]]]:
    ranked = sorted(
        clusters.items(),
        key=lambda item: (
            len(item[1]),
            max((candidate.score for candidate in item[1]), default=0.0),
        ),
        reverse=True,
    )
    return ranked[:limit]


def _cluster_terms(ctx, cluster: str, candidates: list[StageCCandidate]) -> list[str]:
    terms = {candidate.parent for candidate in candidates} | {candidate.child for candidate in candidates}
    primary = getattr(ctx, "primary_family_by_concept", {}) or {}
    doc_freq = getattr(ctx, "concept_doc_freq", {}) or {}
    concept_scores = getattr(ctx, "concept_scores", {}) or {}
    for label, family in primary.items():
        if family == cluster:
            terms.add(label)
    return sorted(
        terms,
        key=lambda label: (
            str(label) not in {cluster},
            -int(doc_freq.get(label, 0) or 0),
            -float(concept_scores.get(label, 0.0) or 0.0),
            str(label),
        ),
    )


def _default_cluster_planner_client(payload: dict[str, Any]) -> dict | str | None:
    try:
        import httpx
    except ImportError:
        log.warning("httpx is not available, skipping Stage C LLM cluster planner")
        return None

    terms = payload.get("terms") if isinstance(payload.get("terms"), list) else []
    components = payload.get("components") if isinstance(payload.get("components"), list) else []
    existing_edges = payload.get("existing_edges") if isinstance(payload.get("existing_edges"), list) else []
    system = (
        "You are a strict taxonomy planner. Return only JSON. "
        "Use only the supplied terms. Edges must be stable is-a or narrower-concept relations. "
        "Reject relatedness, part-of, paper artifacts, datasets-as-methods, and task/result associations. "
        "Do not repeat existing edges. If the child is not a subtype/class/kind of the parent, reject it."
    )
    user = (
        f"Cluster: {payload.get('cluster')}\n"
        f"Batch: {payload.get('batch_index', 1)}/{payload.get('batch_total', 1)}\n"
        "Terms:\n"
        + "\n".join(f"- {term}" for term in terms)
        + "\nExisting edges:\n"
        + json.dumps(existing_edges[:80], ensure_ascii=False)
        + "\nCurrent disconnected components:\n"
        + json.dumps(components[:12], ensure_ascii=False)
        + "\nTask: propose only new edges that connect components or add useful depth. "
        + "For every edge, relation must be is_a and both parent_is_broader_class and child_is_subtype must be true. "
        + "Do not propose used-for, causes, produces, trained-on, derived-from, attribute, or related edges. "
        + "If no valid new taxonomy edge exists, return {\"edges\":[]}.\n"
        + "Return JSON: {\"edges\":[{\"parent\":\"...\",\"child\":\"...\",\"confidence\":0.0,"
        + "\"relation\":\"is_a\",\"parent_is_broader_class\":true,\"child_is_subtype\":true,"
        + "\"rejection_category\":\"none\",\"reason\":\"...\"}]}."
    )
    body = {
        "model": config.llm_model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": 0.0,
        "top_p": float(config.llm_top_p),
        "max_tokens": max(1200, int(config.llm_max_tokens)),  # a plan is a list, the judge's limit fits one verdict
        "response_format": {"type": "json_object"},
    }
    headers = {
        "Authorization": f"Bearer {config.llm_api_key}",
        "Content-Type": "application/json",
    }
    url = f"{config.llm_base_url.rstrip('/')}/chat/completions"
    timeout_seconds = float(payload.get("timeout_seconds") or config.llm_timeout_seconds)
    with httpx.Client(timeout=timeout_seconds) as client:
        response = client.post(url, headers=headers, json=body)
        response.raise_for_status()
        data = response.json()
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        return None
    return message.get("content")
