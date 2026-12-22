from __future__ import annotations

import re
from collections import Counter

from app.config import config
from app.pipeline.term_extraction_cleaning import concept_quality_flags
from app.pipeline.taxonomy_build.edge_scoring import edge_method
from app.pipeline.taxonomy_text import is_low_quality_label

TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)
BAD_PARENT_SINGLE_TOKENS = {
    "also",
    "which",
    "usually",
    "many",
    "significant",
    "typically",
    "over",
    "major",
    "mostly",
    "often",
    "much",
    "several",
    "various",
    "about",
    "around",
    "including",
    "include",
    "among",
    "during",
    "том",
    "числе",
    "около",
    "примерно",
    "также",
    "кез",
    "кезінде",
    "үшін",
    "арқылы",
    "мен",
    "және",
    "немесе",
}
BAD_PARENT_PHRASES = {
    "том числе",
    "в том числе",
    "составляет около",
    "около",
    "кез келген",
    "соның ішінде",
}
VERBISH_SUFFIXES = (
    "ing",
    "ed",
    "ize",
    "ise",
    "ать",
    "ять",
    "ить",
    "еть",
    "ться",
    "ған",
    "ген",
    "атын",
    "етін",
    "ып",
    "іп",
)
FUNCTIONAL_PARENT_TOKENS = {
    "for",
    "to",
    "from",
    "between",
    "after",
    "before",
    "during",
    "which",
    "when",
    "while",
    "для",
    "между",
    "после",
    "до",
    "кроме",
    "того",
    "даже",
    "одна",
    "через",
    "үшін",
    "арқылы",
    "ретінде",
    "болып",
    "кезінде",
    "сияқты",
    "және",
    "мен",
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
}
LOW_TRUST_CONNECTIVITY_METHODS = {
    "component_bridge",
    "component_anchor_bridge",
    "connectivity_repair_fallback",
}
SEMANTIC_ONLY_METHODS = {
    "embedding_clustering",
    "embedding_clustering_secondary_parent",
    "embedding_clustering_relaxed",
}
RELATEDNESS_HEAD_TOKENS = {
    "accuracy",
    "benchmark",
    "bench",
    "choice",
    "choices",
    "code",
    "data",
    "dataset",
    "datasets",
    "evaluation",
    "exemplar",
    "exemplars",
    "feedback",
    "function",
    "instruction",
    "learning",
    "model",
    "models",
    "optimization",
    "prompt",
    "qa",
    "rate",
    "reasoning",
    "setting",
    "size",
    "source",
}


def parent_validity_score(label: str, concept_doc_freq: dict[str, int]) -> float:
    norm = " ".join(TOKEN_RE.findall((label or "").lower())).strip()
    if not norm:
        return 0.0
    toks = norm.split()
    score = 1.0
    if norm in BAD_PARENT_PHRASES:
        return 0.0
    if any(phrase in norm for phrase in BAD_PARENT_PHRASES if " " in phrase):
        score -= 0.50
    functional_hits = sum(1 for t in toks if t in FUNCTIONAL_PARENT_TOKENS)
    if toks:
        score -= 0.45 * (functional_hits / len(toks))
    if len(toks) == 1:
        tok = toks[0]
        if tok in BAD_PARENT_SINGLE_TOKENS:
            score -= 0.70
        if len(tok) < 4:
            score -= 0.30
        if concept_doc_freq.get(label, 0) < config.min_parent_doc_freq:
            score -= 0.25
    if len(toks) <= 2 and all(any(tok.endswith(s) for s in VERBISH_SUFFIXES) for tok in toks):
        score -= 0.45
    if len(toks) > 5:
        score -= 0.25
    return max(0.0, min(1.0, score))


def is_valid_parent_label(label: str, concept_doc_freq: dict[str, int]) -> bool:
    norm = " ".join(TOKEN_RE.findall((label or "").lower())).strip()
    toks = norm.split()
    if not toks:
        return False
    if norm in BAD_PARENT_PHRASES:
        return False
    if any(phrase in norm for phrase in BAD_PARENT_PHRASES if " " in phrase):
        return False
    if len(toks) == 1:
        tok = toks[0]
        if tok in BAD_PARENT_SINGLE_TOKENS:
            return False
        if len(tok) < 4:
            return False
        if concept_doc_freq.get(label, 0) < config.min_parent_doc_freq:
            return False
    if len(toks) == 2 and any(t in BAD_PARENT_SINGLE_TOKENS for t in toks):
        return False
    if len(toks) <= 2 and all(any(tok.endswith(s) for s in VERBISH_SUFFIXES) for tok in toks):
        return False
    return True


def semantic_from_evidence(edge: dict) -> float:
    ev = edge.get("evidence", [])
    if isinstance(ev, dict):
        ev = [ev]
    best = 0.0
    for item in ev:
        if not isinstance(item, dict):
            continue
        sem = max(
            float(item.get("semantic_similarity", 0.0) or 0.0),
            float(item.get("cosine_similarity", 0.0) or 0.0),
            float(item.get("retrieval_evidence_score", 0.0) or 0.0),
        )
        cooc = float(item.get("cooccurrence_support", 0.0) or 0.0)
        lex = float(item.get("lexical_similarity", 0.0) or 0.0)
        # Do not treat plain "similarity" as semantic by default: for several methods
        # it is lexical/mixed and causes false low-semantic rejections.
        if sem <= 0.0:
            continue
        blended = (0.82 * sem) + (0.12 * lex) + (0.06 * cooc)
        best = max(best, sem, blended)
    return best


def evidence_max_value(edge: dict, key: str) -> float:
    ev = edge.get("evidence", [])
    if isinstance(ev, dict):
        ev = [ev]
    best = 0.0
    for item in ev:
        if not isinstance(item, dict):
            continue
        best = max(best, float(item.get(key, 0.0) or 0.0))
    return best


def _singular_token(token: str) -> str:
    token = token.lower().strip()
    if len(token) > 4 and token.endswith("ies"):
        return f"{token[:-3]}y"
    if len(token) > 4 and token.endswith("ses"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _unstable_modifier_tokens(parent: str, child: str) -> set[str]:
    parent_tokens = [_singular_token(t) for t in TOKEN_RE.findall(parent.lower())]
    child_tokens = [_singular_token(t) for t in TOKEN_RE.findall(child.lower())]
    if not parent_tokens or len(child_tokens) <= len(parent_tokens):
        return set()
    parent_counts = Counter(parent_tokens)
    extras: set[str] = set()
    for token in child_tokens:
        count = parent_counts.get(token, 0)
        if count > 0:
            parent_counts[token] = count - 1
        else:
            extras.add(token)
    return extras & NON_STABLE_SPECIALIZATION_MODIFIERS


def _suffix_match(longer: list[str], shorter: list[str]) -> bool:
    return bool(shorter) and len(longer) > len(shorter) and longer[-len(shorter) :] == shorter


def _nominalization_variant(a: str, b: str) -> bool:
    a = _singular_token(a)
    b = _singular_token(b)
    if a == b:
        return True
    return (
        len(a) >= 4
        and len(b) >= 4
        and (a.startswith(b) or b.startswith(a))
        and (a.endswith("ing") or b.endswith("ing"))
    )


def _low_trust_connectivity_relatedness_reason(method: str, parent_tokens: list[str], child_tokens: list[str]) -> str | None:
    if method not in LOW_TRUST_CONNECTIVITY_METHODS:
        return None
    if not parent_tokens or not child_tokens:
        return None

    parent_norm = [_singular_token(t) for t in parent_tokens]
    child_norm = [_singular_token(t) for t in child_tokens]
    shared = set(parent_norm) & set(child_norm)

    if _suffix_match(parent_norm, child_norm):
        return "reversed_lexical_specialization"

    if (
        len(parent_norm) >= 2
        and len(child_norm) >= 2
        and parent_norm[-1] == child_norm[-1]
        and parent_norm[0] != child_norm[0]
        and parent_norm[-1] in RELATEDNESS_HEAD_TOKENS
    ):
        return "related_sibling_edge"

    if (
        len(parent_norm) >= 2
        and len(child_norm) >= 2
        and parent_norm[0] == child_norm[0]
        and parent_norm[-1] != child_norm[-1]
        and (parent_norm[0] in RELATEDNESS_HEAD_TOKENS or parent_norm[-1] in RELATEDNESS_HEAD_TOKENS)
    ):
        return "related_sibling_edge"

    if (
        len(parent_norm) == 2
        and len(child_norm) == 2
        and parent_norm[0] == child_norm[0]
        and _nominalization_variant(parent_norm[-1], child_norm[-1])
    ):
        return "related_nominalization_edge"

    if (
        len(parent_norm) >= 2
        and len(child_norm) >= 2
        and shared
        and shared <= RELATEDNESS_HEAD_TOKENS
        and not _suffix_match(child_norm, parent_norm)
        and not _suffix_match(parent_norm, child_norm)
    ):
        return "related_cross_token_edge"

    return None


def _is_acronym_like(token: str) -> bool:
    token = _singular_token(token)
    if not (2 <= len(token) <= 6) or not token.isalpha():
        return False
    vowels = sum(1 for ch in token if ch in "aeiou")
    return vowels <= 1


def _semantic_only_acronym_reason(
    method: str,
    parent_tokens: list[str],
    child_tokens: list[str],
    *,
    semantic: float,
    effective_lex: float,
    cooc: float,
) -> str | None:
    if method not in SEMANTIC_ONLY_METHODS:
        return None
    if len(parent_tokens) != 1 or len(child_tokens) < 2:
        return None
    parent = _singular_token(parent_tokens[0])
    child_norm = {_singular_token(t) for t in child_tokens}
    if parent in child_norm:
        return None
    if not _is_acronym_like(parent):
        return None
    if effective_lex <= 0.05 and cooc < 0.01 and semantic < 0.90:
        return "semantic_only_acronym_parent"
    return None


def edge_rejection_reason(
    edge: dict,
    concept_doc_freq: dict[str, int],
    min_score: float,
    recovery_mode: bool = False,
) -> str | None:
    parent = edge["hypernym"]
    child = edge["hyponym"]
    method = edge_method(edge)
    if not is_valid_parent_label(parent, concept_doc_freq):
        return "invalid_parent_label"
    if parent_validity_score(parent, concept_doc_freq) < 0.42:
        return "low_parent_validity"
    parent_flags = concept_quality_flags(parent)
    child_flags = concept_quality_flags(child)
    hard_parent_flags = parent_flags - {"weak_single_anchor"}
    hard_child_flags = child_flags - {"weak_single_anchor"}
    if hard_parent_flags or hard_child_flags:
        return "low_quality_label"
    if is_low_quality_label(parent) or is_low_quality_label(child):
        return "low_quality_label"
    pt = TOKEN_RE.findall(parent.lower())
    ct = TOKEN_RE.findall(child.lower())
    recovery_sim_floor = float(config.recovery_lexical_override_similarity)
    recovery_lex_floor = float(config.recovery_lexical_override_lexical)
    recovery_score_floor = float(config.recovery_lexical_override_min_score)
    if len(pt) == 1 and len(ct) == 1:
        semantic = semantic_from_evidence(edge)
        score = float(edge.get("score", 0.0))
        sim = evidence_max_value(edge, "similarity")
        lex = evidence_max_value(edge, "lexical_similarity")
        recovery_single_ok = (
            recovery_mode
            and method in {
                "component_bridge",
                "component_anchor_bridge",
                "connectivity_repair_fallback",
                "orphan_safe_link",
            }
            and sim >= recovery_sim_floor
            and lex >= recovery_lex_floor
            and score >= recovery_score_floor
        )
        if not (
            (method in {"component_bridge", "component_anchor_bridge"} and score >= 0.72 and semantic >= 0.60)
            or (method == "component_anchor_bridge" and sim >= 0.62 and lex >= 0.28 and score >= 0.60)
            or recovery_single_ok
        ):
            return "single_to_single"
    if len(pt) > len(ct) + 1:
        return "parent_too_long"
    if float(edge.get("score", 0.0)) < min_score:
        return "score_below_threshold"
    semantic = semantic_from_evidence(edge)
    score = float(edge.get("score", 0.0))
    sim = evidence_max_value(edge, "similarity")
    lex = evidence_max_value(edge, "lexical_similarity")
    cooc = evidence_max_value(edge, "cooccurrence_support")
    token_lex = 0.0
    if pt and ct:
        token_lex = len(set(pt) & set(ct)) / max(1, len(set(pt) | set(ct)))
    effective_lex = max(lex, token_lex)
    generic_parent = "weak_single_anchor" in parent_flags and not hard_parent_flags
    generic_child = "weak_single_anchor" in child_flags and not hard_child_flags

    connectivity_relatedness_reason = _low_trust_connectivity_relatedness_reason(method, pt, ct)
    if connectivity_relatedness_reason:
        return connectivity_relatedness_reason

    semantic_only_acronym_reason = _semantic_only_acronym_reason(
        method,
        pt,
        ct,
        semantic=semantic,
        effective_lex=effective_lex,
        cooc=cooc,
    )
    if semantic_only_acronym_reason:
        return semantic_only_acronym_reason

    if generic_child:
        keep_generic_child = (
            method in {"hearst", "hearst_trigger_fallback"}
            and score >= max(min_score + 0.08, 0.72)
            and max(semantic, sim) >= 0.58
            and effective_lex >= 0.18
        )
        if not keep_generic_child:
            return "generic_anchor_child"

    if generic_parent:
        if _unstable_modifier_tokens(parent, child):
            return "generic_anchor_parent"
        parent_df = int(concept_doc_freq.get(parent, 0))
        keep_generic_parent = (
            parent_df >= max(config.generic_anchor_parent_min_doc_freq, config.min_parent_doc_freq)
            and (
                (
                    method in {"hearst", "hearst_trigger_fallback"}
                    and score >= max(min_score, 0.68)
                    and effective_lex >= 0.12
                )
                or (
                    score >= config.generic_anchor_parent_min_score
                    and (semantic >= 0.58 or effective_lex >= 0.24)
                )
            )
        )
        if not keep_generic_parent:
            return "generic_anchor_parent"

    if semantic > 0:
        parent_validity = parent_validity_score(parent, concept_doc_freq)
        semantic_floor = 0.55
        if recovery_mode and method in {
            "component_bridge",
            "component_anchor_bridge",
            "connectivity_repair_fallback",
            "orphan_safe_link",
        }:
            semantic_floor -= 0.08 * max(0.0, parent_validity - 0.5)
            semantic_floor -= 0.10 * max(0.0, sim - 0.5)
            semantic_floor -= 0.06 * max(0.0, effective_lex - 0.2)
            semantic_floor = max(0.42, semantic_floor)
    else:
        semantic_floor = 0.0
        effective_lex = max(effective_lex, 0.0)

    if semantic > 0 and semantic < semantic_floor:
        if method in {"component_bridge", "component_anchor_bridge"} and float(edge.get("score", 0.0)) >= 0.68:
            return None
        if method == "component_anchor_bridge" and sim >= 0.58 and lex >= 0.18:
            return None
        if method in {"hearst", "hearst_trigger_fallback"} and sim >= 0.16 and float(edge.get("score", 0.0)) >= 0.56:
            return None
        if (
            recovery_mode
            and method == "component_anchor_bridge"
            and parent_validity >= 0.55
            and sim >= 0.50
            and effective_lex >= 0.12
            and float(edge.get("score", 0.0)) >= max(0.54, recovery_score_floor - 0.04)
        ):
            return None
        if (
            recovery_mode
            and method in {
                "component_bridge",
                "component_anchor_bridge",
                "connectivity_repair_fallback",
                "orphan_safe_link",
            }
            and sim >= recovery_sim_floor
            and effective_lex >= recovery_lex_floor
            and float(edge.get("score", 0.0)) >= recovery_score_floor
        ):
            return None
        return "low_semantic_evidence"
    return None


def is_edge_plausible(edge: dict, concept_doc_freq: dict[str, int], min_score: float) -> bool:
    return edge_rejection_reason(edge, concept_doc_freq, min_score) is None


def connectivity_min_score(edge: dict, base_min_score: float, recovery_mode: bool) -> float:
    if not recovery_mode:
        return base_min_score
    method = edge_method(edge)
    if method not in {"component_bridge", "component_anchor_bridge", "connectivity_repair_fallback", "orphan_safe_link"}:
        return base_min_score
    return max(0.48, base_min_score - 0.05)


def format_reason_counts(counts: Counter[str], max_items: int = 5) -> str:
    if not counts:
        return "none"
    return ", ".join(f"{k}={v}" for k, v in counts.most_common(max_items))
