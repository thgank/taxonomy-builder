from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from app.config import config
from app.job_helper import add_job_event
from app.pipeline.llm_client import LlmEdgeJudgment, judge_edge
from app.pipeline.taxonomy_text import tokenize

LLM_METHODS = {
    "embedding_clustering",
    "embedding_clustering_relaxed",
    "component_bridge",
    "component_anchor_bridge",
    "orphan_safe_link",
    "connectivity_repair_fallback",
    "root_consolidation",
    "orientation_sanity_rewrite",
}
SOFT_REJECT_REASONS = {"score_below_threshold", "low_semantic_evidence", "single_to_single"}
FORCE_ACCEPT_REASONS = {"score_below_threshold", "low_semantic_evidence", "single_to_single"}
DEFAULT_LOW_TRUST_REPAIR_METHODS = {
    "component_anchor_bridge",
    "connectivity_repair_fallback",
    "component_bridge",
}
NON_STABLE_SPECIALIZATION_MODIFIERS = {
    "additional",
    "better",
    "different",
    "extra",
    "generation",
    "higher",
    "large",
    "larger",
    "less",
    "lower",
    "more",
    "most",
    "new",
    "other",
    "resource",
    "small",
    "smaller",
    "various",
    "worse",
}
ALLOWED_SINGLE_TOKEN_SPECIALIZATION_PARENTS = {
    "attention",
    "data",
    "decoder",
    "encoder",
    "feedback",
    "instruction",
    "language",
    "model",
    "preference",
    "prompt",
    "reasoning",
    "reward",
    "sentence",
    "thought",
}

SYSTEM_PROMPT = (
    "You are a taxonomy edge validator. Judge whether parent -> child is a valid taxonomic relation.\n"
    "Return only valid JSON. Do not include markdown.\n"
    "Be strict: taxonomy edges require a stable subtype/class/narrower-concept relation, not general relatedness."
)


@dataclass(frozen=True)
class LlmApplication:
    judgment: LlmEdgeJudgment
    llm_score: float
    final_score: float
    hard_reject: bool = False
    reversed: bool = False


def _setting(ctx: Any, name: str) -> Any:
    return getattr(getattr(ctx, "settings", None), name, getattr(config, name))


def normalized_pair_key(parent: str, child: str) -> tuple[str, str]:
    def norm(label: str) -> str:
        tokens = tokenize(label or "")
        return " ".join(tokens) if tokens else str(label or "").strip().lower()

    return norm(parent), norm(child)


def lexical_specialization(parent: str, child: str) -> bool:
    parent_tokens = tokenize(parent or "")
    child_tokens = tokenize(child or "")
    if not parent_tokens or not child_tokens or len(child_tokens) <= len(parent_tokens):
        return False
    parent_set = set(parent_tokens)
    child_set = set(child_tokens)
    shared_head = parent_tokens[-1] == child_tokens[-1]
    suffix_match = len(child_tokens) >= len(parent_tokens) and child_tokens[-len(parent_tokens) :] == parent_tokens
    if not (shared_head or suffix_match or parent_set.issubset(child_set)):
        return False
    extra_tokens = [token for token in child_tokens if token not in parent_set]
    if not extra_tokens:
        return False
    if any(token in NON_STABLE_SPECIALIZATION_MODIFIERS for token in extra_tokens):
        return False
    if (
        len(parent_tokens) == 1
        and len(parent_tokens[0]) < 6
        and parent_tokens[0] not in ALLOWED_SINGLE_TOKEN_SPECIALIZATION_PARENTS
    ):
        return False
    return True


def _looks_like_strong_taxonomic_edge(
    edge: dict,
    features: dict[str, float | str],
    final_score: float,
    min_score: float,
    rejection_reason: str | None,
) -> bool:
    if rejection_reason and rejection_reason not in FORCE_ACCEPT_REASONS:
        return False
    parent = str(edge.get("hypernym", "") or "")
    child = str(edge.get("hyponym", "") or "")
    parent_validity = float(features.get("parent_validity", 0.0) or 0.0)
    semantic = float(features.get("semantic_similarity", 0.0) or 0.0)
    lexical = float(features.get("lexical_similarity", 0.0) or 0.0)
    method = str(features.get("method") or "").lower()
    if lexical_specialization(parent, child):
        return (
            parent_validity >= 0.55
            and final_score >= max(min_score - 0.02, 0.58)
            and max(semantic, lexical) >= 0.50
        )
    if method in {"hearst", "hearst_trigger_fallback"}:
        return (
            parent_validity >= 0.55
            and final_score >= max(min_score + 0.04, 0.62)
            and max(semantic, lexical) >= 0.54
        )
    return False


def llm_accept_floor(item: dict, ctx: Any | None = None) -> float:
    min_score = float(item.get("min_score", item["edge"].get("score", 0.0)) or 0.0)
    accept_conf = float(
        getattr(getattr(ctx, "settings", None), "llm_accept_confidence", config.llm_accept_confidence)
        if ctx is not None
        else config.llm_accept_confidence
    )
    confidence = float(item.get("llm_score", 0.0) or 0.0)
    margin = 0.03 if confidence >= (0.55 + (0.45 * accept_conf)) else 0.01
    return max(0.64, min(0.92, min_score + margin))


def should_force_accept(item: dict, rejection_reason: str | None) -> bool:
    if not item.get("llm_forced_accept"):
        return False
    return rejection_reason in FORCE_ACCEPT_REASONS


def _risk_score(features: dict[str, float | str], final_score: float, rejection_reason: str | None) -> float:
    uncertainty = 1.0 - abs((2.0 * final_score) - 1.0)
    parent_validity = float(features.get("parent_validity", 0.0) or 0.0)
    lexical = float(features.get("lexical_similarity", 0.0) or 0.0)
    df_gap = float(features.get("df_gap", 0.0) or 0.0)
    inversion = 1.0 if df_gap < -1.0 else 0.0
    risk = (0.35 * uncertainty) + (0.25 * max(0.0, 0.55 - parent_validity)) + (0.20 * (1.0 - lexical)) + (0.20 * inversion)
    if rejection_reason:
        risk += 0.10
    return max(0.0, min(1.0, risk))


def orientation_risk(features: dict[str, float | str]) -> bool:
    parent_df = float(features.get("parent_doc_freq", 0.0) or 0.0)
    child_df = float(features.get("child_doc_freq", 0.0) or 0.0)
    token_gap = float(features.get("token_len_gap", 0.0) or 0.0)
    return (child_df - parent_df) >= 2.0 and token_gap >= 0.0


def should_judge_candidate(
    ctx: Any,
    edge: dict,
    features: dict[str, float | str],
    final_score: float,
    min_score: float,
    rejection_reason: str | None,
) -> bool:
    if not bool(_setting(ctx, "llm_edge_judge_enabled")):
        return False
    if int(_setting(ctx, "llm_max_candidates_per_job")) <= 0:
        return False
    method = str(features.get("method") or "").lower()
    parent = str(edge.get("hypernym", "") or "")
    child = str(edge.get("hyponym", "") or "")
    if method in {"family_backbone", "backbone_root"}:
        return False
    if method in {"lexical_specialization", "domain_head_parent", "family_backbone", "backbone_root"} and lexical_specialization(parent, child):
        return False
    if _looks_like_strong_taxonomic_edge(edge, features, final_score, min_score, rejection_reason):
        return False

    risk = _risk_score(features, final_score, rejection_reason)
    near_threshold = abs(final_score - min_score) <= float(_setting(ctx, "llm_near_threshold_margin"))
    stage_method_risk = (
        method in {"root_consolidation", "orientation_sanity_rewrite"}
        and risk >= max(0.30, float(_setting(ctx, "llm_min_risk_score")) - 0.10)
    )
    return (
        risk >= float(_setting(ctx, "llm_min_risk_score"))
        or near_threshold
        or rejection_reason in SOFT_REJECT_REASONS
        or stage_method_risk
        or orientation_risk(features)
    )


def select_llm_candidates(ctx: Any, candidates: list[dict]) -> list[dict]:
    selected = [
        item
        for item in candidates
        if should_judge_candidate(
            ctx,
            item["edge"],
            item["features"],
            float(item["final_score"]),
            float(item["min_score"]),
            item.get("rejection_reason"),
        )
    ]
    selected.sort(
        key=lambda item: (
            -_risk_score(item["features"], float(item["final_score"]), item.get("rejection_reason")),
            abs(float(item["final_score"]) - float(item["min_score"])),
        )
    )
    return selected[: max(0, int(_setting(ctx, "llm_max_candidates_per_job")))]


def _evidence_snippets(ctx: Any, edge: dict, top_k: int) -> list[str]:
    snippets: list[str] = []
    evidence = edge.get("evidence", {})
    evidence_items = evidence if isinstance(evidence, list) else [evidence]
    for item in evidence_items:
        if not isinstance(item, dict):
            continue
        for snippet in item.get("retrieval_snippets") or []:
            if isinstance(snippet, dict) and snippet.get("snippet"):
                snippets.append(str(snippet["snippet"]).strip())

    evidence_index = getattr(ctx, "evidence_index", {}) or {}
    for label in (edge.get("hypernym"), edge.get("hyponym")):
        for item in evidence_index.get(label, []):
            snippet = str(item.get("snippet") or "").strip()
            if snippet:
                snippets.append(snippet)

    out: list[str] = []
    seen: set[str] = set()
    for snippet in snippets:
        normalized = " ".join(snippet.split())
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        out.append(normalized[:700])
        if len(out) >= top_k:
            break
    return out


def _edge_method(item: dict) -> str:
    features = item.get("features") or {}
    method = str(features.get("method") or item.get("method") or "").strip().lower()
    if method:
        return method
    evidence = (item.get("edge") or {}).get("evidence") or {}
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        return ""
    return str(evidence.get("method") or "").strip().lower()


def build_judge_payload(ctx: Any, edge: dict, features: dict[str, float | str]) -> dict:
    top_k = max(1, int(_setting(ctx, "llm_prompt_evidence_top_k")))
    snippets = _evidence_snippets(ctx, edge, top_k)
    numbered = "\n".join(f"{idx}. {snippet}" for idx, snippet in enumerate(snippets, start=1))
    if not numbered:
        numbered = "None"

    user_prompt = f"""Language: {features.get("lang", "en")}

Candidate edge:
Parent: {edge.get("hypernym", "")}
Child: {edge.get("hyponym", "")}

Question:
Is "Parent -> Child" a correct taxonomy edge?

Taxonomy relation means:
- child is a subtype, instance class, or narrower concept of parent
- parent is more general than child

Reject:
- merely related concepts
- part-of relations unless explicitly configured as allowed
- reversed direction
- noisy/generic labels
- paper artifacts: figure, table, appendix, section, conference paper
- evaluation artifacts: score, result, answer, leaderboard, benchmark split
- contextual phrases: each model, every task, how much, only
- attribute/value relations rather than subtype relations
- component/part relations rather than subtype relations

Accept only if the child names a stable subtype, class, method, task type, model type, dataset type,
or linguistic/ML concept under the parent.

Signals:
base_score={features.get("base_score", 0.0)}
semantic_similarity={features.get("semantic_similarity", 0.0)}
lexical_similarity={features.get("lexical_similarity", 0.0)}
cooccurrence_support={features.get("cooccurrence_support", 0.0)}
parent_doc_freq={features.get("parent_doc_freq", 0.0)}
child_doc_freq={features.get("child_doc_freq", 0.0)}
method={features.get("method", "unknown")}

Evidence snippets:
{numbered}

Return JSON with this schema:
{{
  "decision": "accept|reject|reverse|unsure",
  "confidence": 0.0,
  "relation": "is_a|part_of|related|not_taxonomic|unknown",
  "correct_parent": null,
  "correct_child": null,
  "rejection_category": "not_subtype|part_of|attribute|paper_artifact|evaluation_artifact|generic_label|unknown",
  "reason": "short reason"
}}"""
    return {
        "enabled": True,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
    }


def llm_score_from_judgment(judgment: LlmEdgeJudgment) -> float:
    if judgment.decision == "accept" and judgment.relation == "is_a":
        return 0.55 + (0.45 * judgment.confidence)
    if judgment.decision == "reverse":
        return 0.20
    if judgment.decision == "reject":
        return 0.10 + (0.20 * (1.0 - judgment.confidence))
    return 0.50


def _low_trust_repair_methods(ctx: Any) -> set[str]:
    return set(getattr(getattr(ctx, "settings", None), "repair_edge_low_trust_methods", DEFAULT_LOW_TRUST_REPAIR_METHODS))


def _strong_reject_categories(ctx: Any) -> set[str]:
    return set(
        getattr(
            getattr(ctx, "settings", None),
            "repair_edge_strong_reject_categories",
            ("paper_artifact", "evaluation_artifact", "generic_label", "attribute", "part_of"),
        )
    )


def _is_hard_reject(ctx: Any, method: str, judgment: LlmEdgeJudgment) -> bool:
    if judgment.decision != "reject":
        return False
    confidence = float(judgment.confidence or 0.0)
    method = (method or "").lower()
    if method not in _low_trust_repair_methods(ctx):
        return confidence >= float(_setting(ctx, "llm_reject_confidence"))
    category = str(judgment.rejection_category or "unknown").lower()
    if category in _strong_reject_categories(ctx):
        return confidence >= float(_setting(ctx, "llm_reject_confidence"))
    return confidence >= float(_setting(ctx, "repair_edge_strong_reject_confidence"))


def _llm_feature_vector(
    judgment: LlmEdgeJudgment,
    llm_score: float,
    *,
    hard_reject: bool,
) -> dict[str, float]:
    return {
        "llm_score": round(llm_score, 6),
        "llm_confidence": round(judgment.confidence, 6),
        "llm_decision_accept": 1.0 if judgment.decision == "accept" else 0.0,
        "llm_decision_reject": 1.0 if judgment.decision == "reject" else 0.0,
        "llm_hard_reject": 1.0 if hard_reject else 0.0,
        "llm_soft_reject": 1.0 if judgment.decision == "reject" and not hard_reject else 0.0,
        "llm_decision_reverse": 1.0 if judgment.decision == "reverse" else 0.0,
        "llm_relation_is_a": 1.0 if judgment.relation == "is_a" else 0.0,
    }


def _trusted_correct_labels(ctx: Any, edge: dict, judgment: LlmEdgeJudgment) -> tuple[str, str]:
    labels = set(getattr(ctx, "concept_labels", []) or [])
    parent = judgment.correct_parent if judgment.correct_parent in labels else None
    child = judgment.correct_child if judgment.correct_child in labels else None
    if parent and child and parent != child:
        return parent, child
    return str(edge["hyponym"]), str(edge["hypernym"])


def apply_llm_judgment(
    ctx: Any,
    item: dict,
    existing_keys: set[tuple[str, str]],
    http_client: Any | None = None,
) -> LlmApplication | None:
    edge = item["edge"]
    features = item["features"]
    method = _edge_method(item)
    judgment = judge_edge(build_judge_payload(ctx, edge, features), http_client=http_client)
    if judgment is None:
        return None

    llm_score = llm_score_from_judgment(judgment)
    hard_reject = _is_hard_reject(ctx, method, judgment)
    current_score = float(item["final_score"])
    alpha = max(0.0, min(1.0, float(_setting(ctx, "llm_score_blend_alpha"))))
    final_score = ((1.0 - alpha) * current_score) + (alpha * llm_score)
    reversed_edge = False

    if hard_reject:
        final_score = min(final_score, 0.45)
    elif (
        judgment.decision == "accept"
        and judgment.relation == "is_a"
        and judgment.confidence >= float(_setting(ctx, "llm_accept_confidence"))
    ):
        item["llm_forced_accept"] = True
        final_score = max(final_score, llm_accept_floor(item, ctx))
    elif judgment.decision == "reverse" and judgment.confidence >= float(_setting(ctx, "llm_reverse_confidence")):
        parent, child = _trusted_correct_labels(ctx, edge, judgment)
        if parent != child and parent in getattr(ctx, "concept_map", {}) and child in getattr(ctx, "concept_map", {}):
            reverse_key = (parent, child)
            original_key = (edge["hypernym"], edge["hyponym"])
            if reverse_key == original_key or reverse_key not in existing_keys:
                edge["hypernym"] = parent
                edge["hyponym"] = child
                existing_keys.discard(original_key)
                existing_keys.add(reverse_key)
                reversed_edge = True
                # `llm_score` rates the old direction, the judge vouches for the new one.
                vouched = llm_score_from_judgment(replace(judgment, decision="accept", relation="is_a"))
                final_score = ((1.0 - alpha) * current_score) + (alpha * vouched)

    final_score = max(0.0, min(1.0, final_score))
    features.update(_llm_feature_vector(judgment, llm_score, hard_reject=hard_reject))
    evidence = edge.get("evidence", {})
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        evidence = {}
    evidence["llm"] = {
        "model": config.llm_model,
        "decision": judgment.decision,
        "confidence": round(judgment.confidence, 4),
        "relation": judgment.relation,
        "rejection_category": judgment.rejection_category,
        "reason": judgment.reason,
        "score": round(llm_score, 4),
        "raw": judgment.raw,
        "hard_reject": hard_reject,
    }
    if reversed_edge:
        evidence["llm"]["reversed"] = True
    edge["evidence"] = evidence
    edge["score"] = round(final_score, 4)
    item["final_score"] = final_score
    item["llm_judgment"] = judgment
    item["llm_score"] = llm_score
    item["llm_reversed"] = reversed_edge
    return LlmApplication(
        judgment=judgment,
        llm_score=llm_score,
        final_score=final_score,
        hard_reject=hard_reject,
        reversed=reversed_edge,
    )


def _preferred_application(current: LlmApplication | None, candidate: LlmApplication) -> LlmApplication:
    if current is None:
        return candidate
    if current.hard_reject != candidate.hard_reject:
        return candidate if candidate.hard_reject else current
    current_conf = current.judgment.confidence
    candidate_conf = candidate.judgment.confidence
    if abs(candidate_conf - current_conf) <= 0.05:
        priority = {"accept": 3, "reverse": 2, "reject": 1, "unsure": 0}
        if priority.get(candidate.judgment.decision, 0) > priority.get(current.judgment.decision, 0):
            return candidate
    if candidate_conf > current_conf:
        return candidate
    return current


def _attach_propagated_llm(item: dict, application: LlmApplication, *, hard_reject: bool) -> None:
    judgment = application.judgment
    llm_score = application.llm_score
    item["features"].update(_llm_feature_vector(judgment, llm_score, hard_reject=hard_reject))
    evidence = item["edge"].get("evidence", {})
    if isinstance(evidence, list):
        evidence = evidence[0] if evidence and isinstance(evidence[0], dict) else {}
    if not isinstance(evidence, dict):
        evidence = {}
    evidence["llm"] = {
        "model": config.llm_model,
        "decision": judgment.decision,
        "confidence": round(judgment.confidence, 4),
        "relation": judgment.relation,
        "rejection_category": judgment.rejection_category,
        "reason": judgment.reason,
        "score": round(llm_score, 4),
        "raw": judgment.raw,
        "propagated": True,
        "hard_reject": hard_reject,
    }
    item["edge"]["evidence"] = evidence
    item["llm_judgment"] = judgment
    item["llm_score"] = llm_score


def propagate_llm_verdicts(ctx: Any, candidates: list[dict]) -> int:
    by_key: dict[tuple[str, str], LlmApplication] = {}
    for item in candidates:
        judgment = item.get("llm_judgment")
        if not isinstance(judgment, LlmEdgeJudgment):
            continue
        application = LlmApplication(
            judgment=judgment,
            llm_score=float(item.get("llm_score", llm_score_from_judgment(judgment))),
            final_score=float(item.get("final_score", item["edge"].get("score", 0.0)) or 0.0),
            hard_reject=bool(item.get("llm_forced_reject")),
            reversed=bool(item.get("llm_reversed")),
        )
        key = normalized_pair_key(item["edge"]["hypernym"], item["edge"]["hyponym"])
        by_key[key] = _preferred_application(by_key.get(key), application)

    propagated = 0
    accept_conf = float(_setting(ctx, "llm_accept_confidence"))
    for item in candidates:
        key = normalized_pair_key(item["edge"]["hypernym"], item["edge"]["hyponym"])
        application = by_key.get(key)
        if application is None:
            continue
        judgment = application.judgment
        method = _edge_method(item)
        hard_reject = _is_hard_reject(ctx, method, judgment)
        already_direct = item.get("llm_judgment") is judgment
        if not already_direct:
            _attach_propagated_llm(item, application, hard_reject=hard_reject)
            propagated += 1

        if hard_reject:
            item["final_score"] = min(float(item.get("final_score", 0.0) or 0.0), 0.45)
            item["edge"]["score"] = min(float(item["edge"].get("score", 0.0) or 0.0), 0.45)
            item["llm_forced_reject"] = True
            item["rejection_reason"] = "llm_reject"
        elif judgment.decision == "accept" and judgment.relation == "is_a" and judgment.confidence >= accept_conf:
            item["llm_forced_accept"] = True
            accept_floor = llm_accept_floor(item, ctx)
            item["final_score"] = max(float(item.get("final_score", 0.0) or 0.0), application.final_score, accept_floor)
            item["edge"]["score"] = max(float(item["edge"].get("score", 0.0) or 0.0), accept_floor)
    return propagated


def apply_llm_to_candidates(
    ctx: Any,
    candidates: list[dict],
    http_client: Any | None = None,
    extra_existing_keys: set[tuple[str, str]] | None = None,
) -> int:
    selected = select_llm_candidates(ctx, candidates)
    existing_keys = {(item["edge"]["hypernym"], item["edge"]["hyponym"]) for item in candidates}
    if extra_existing_keys:
        existing_keys.update(extra_existing_keys)
    applied = 0
    total = len(selected)
    for idx, item in enumerate(selected, start=1):
        if apply_llm_judgment(ctx, item, existing_keys, http_client=http_client) is not None:
            applied += 1
        if total >= 5 and (idx % 5 == 0 or idx == total):
            try:
                add_job_event(
                    getattr(ctx, "session", None),
                    getattr(ctx, "job_id", None),
                    "INFO",
                    f"LLM edge judge progress: {idx}/{total} candidates scored",
                )
            except Exception:
                pass
    propagate_llm_verdicts(ctx, candidates)
    return applied
