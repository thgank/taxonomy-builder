from __future__ import annotations

from typing import Any

from app.pipeline.term_extraction_cleaning import concept_quality_flags
from app.pipeline.taxonomy_build.edge_filters import parent_validity_score
from app.pipeline.taxonomy_text import is_low_quality_label, tokenize

NON_STABLE_MODIFIERS = {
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
    "source",
    "small",
    "smaller",
    "target",
    "various",
}

ALLOWED_SINGLE_TOKEN_PARENTS = {
    "analysis",
    "attention",
    "classification",
    "clustering",
    "data",
    "decoder",
    "detection",
    "encoder",
    "energy",
    "estimation",
    "feedback",
    "game",
    "generation",
    "instruction",
    "language",
    "learning",
    "medicine",
    "model",
    "preference",
    "prediction",
    "prompt",
    "recommendation",
    "reduction",
    "reasoning",
    "regression",
    "robot",
    "robotics",
    "reward",
    "security",
    "segmentation",
    "sentence",
    "space",
    "sport",
    "system",
    "task",
    "thought",
    "tool",
    "vision",
}
DOMAIN_HEAD_PARENTS = ALLOWED_SINGLE_TOKEN_PARENTS | {
    "dataset",
    "datasets",
    "function",
    "modeling",
    "optimization",
}


def _singular(token: str) -> str:
    token = token.lower().strip()
    if len(token) > 4 and token.endswith("ies"):
        return f"{token[:-3]}y"
    if len(token) > 4 and token.endswith("ses"):
        return token[:-2]
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _canonical_tokens(label: str) -> list[str]:
    return [_singular(token) for token in tokenize(label)]


def _has_hard_flags(label: str) -> bool:
    return bool(concept_quality_flags(label) - {"weak_single_anchor"})


def _child_extra_tokens(parent_tokens: list[str], child_tokens: list[str]) -> list[str]:
    parent_counts: dict[str, int] = {}
    for token in parent_tokens:
        parent_counts[token] = parent_counts.get(token, 0) + 1
    extra: list[str] = []
    for token in child_tokens:
        count = parent_counts.get(token, 0)
        if count > 0:
            parent_counts[token] = count - 1
        else:
            extra.append(token)
    return extra


def _is_lexical_child(parent_tokens: list[str], child_tokens: list[str]) -> bool:
    if not parent_tokens or not child_tokens or len(child_tokens) <= len(parent_tokens):
        return False
    if len(parent_tokens) == 1:
        return child_tokens[-1] == parent_tokens[0]
    return child_tokens[-len(parent_tokens) :] == parent_tokens


def extract_lexical_specialization_pairs(
    concepts: list[Any],
    concept_doc_freq: dict[str, int],
    *,
    min_parent_doc_freq: int,
    max_pairs: int,
) -> list[dict]:
    if max_pairs <= 0 or len(concepts) < 2:
        return []

    labels = [str(concept.canonical) for concept in concepts if getattr(concept, "canonical", None)]
    label_scores = {str(concept.canonical): float(getattr(concept, "score", 0.0) or 0.0) for concept in concepts}
    token_map = {label: _canonical_tokens(label) for label in labels}
    out: list[dict] = []
    used: set[tuple[str, str]] = set()

    for parent in labels:
        parent_tokens = token_map[parent]
        if not parent_tokens:
            continue
        if _has_hard_flags(parent) or is_low_quality_label(parent):
            continue
        if int(concept_doc_freq.get(parent, 0)) < min_parent_doc_freq:
            continue
        if parent_validity_score(parent, concept_doc_freq) < 0.42:
            continue
        if len(parent_tokens) == 1 and parent_tokens[0] not in ALLOWED_SINGLE_TOKEN_PARENTS:
            continue

        for child in labels:
            if child == parent:
                continue
            child_tokens = token_map[child]
            if not _is_lexical_child(parent_tokens, child_tokens):
                continue
            if _has_hard_flags(child) or is_low_quality_label(child):
                continue
            extra = _child_extra_tokens(parent_tokens, child_tokens)
            if not extra or any(token in NON_STABLE_MODIFIERS for token in extra):
                continue
            if len(extra) > 2 and len(parent_tokens) == 1:
                continue
            key = (parent, child)
            if key in used:
                continue

            parent_df = int(concept_doc_freq.get(parent, 0))
            child_df = int(concept_doc_freq.get(child, 0))
            df_bonus = 0.04 if parent_df >= child_df else -0.03
            child_quality = min(0.05, 0.06 * label_scores.get(child, 0.0))
            score = max(0.66, min(0.82, 0.70 + df_bonus + child_quality))
            lexical = len(set(parent_tokens) & set(child_tokens)) / max(1, len(set(parent_tokens) | set(child_tokens)))
            out.append(
                {
                    "hypernym": parent,
                    "hyponym": child,
                    "score": round(score, 4),
                    "evidence": {
                        "method": "lexical_specialization",
                        "lexical_similarity": round(lexical, 4),
                        "similarity": round(score, 4),
                        "parent_doc_freq": parent_df,
                        "child_doc_freq": child_df,
                        "modifier_tokens": extra,
                    },
                }
            )
            used.add(key)

    out.sort(
        key=lambda edge: (
            float(edge.get("score", 0.0) or 0.0),
            int(concept_doc_freq.get(edge["hypernym"], 0)),
            int(concept_doc_freq.get(edge["hyponym"], 0)),
        ),
        reverse=True,
    )
    return out[:max_pairs]


def extract_domain_head_parent_pairs(
    concepts: list[Any],
    concept_doc_freq: dict[str, int],
    *,
    min_parent_doc_freq: int,
    max_pairs: int,
) -> list[dict]:
    if max_pairs <= 0 or len(concepts) < 2:
        return []

    labels = [str(concept.canonical) for concept in concepts if getattr(concept, "canonical", None)]
    label_scores = {str(concept.canonical): float(getattr(concept, "score", 0.0) or 0.0) for concept in concepts}
    token_map = {label: _canonical_tokens(label) for label in labels}
    by_single_parent: dict[str, str] = {
        tokens[0]: label
        for label, tokens in token_map.items()
        if len(tokens) == 1 and tokens[0] in DOMAIN_HEAD_PARENTS
    }
    out: list[dict] = []
    used: set[tuple[str, str]] = set()

    for child in labels:
        child_tokens = token_map[child]
        if len(child_tokens) < 2 or len(child_tokens) > 3:
            continue
        head = child_tokens[-1]
        parent = by_single_parent.get(head)
        if not parent or parent == child:
            continue
        if _has_hard_flags(parent) or _has_hard_flags(child):
            continue
        if is_low_quality_label(parent) or is_low_quality_label(child):
            continue
        if int(concept_doc_freq.get(parent, 0)) < min_parent_doc_freq:
            continue
        if parent_validity_score(parent, concept_doc_freq) < 0.42:
            continue
        extra = child_tokens[:-1]
        if not extra or any(token in NON_STABLE_MODIFIERS for token in extra):
            continue
        if len(extra) >= 2 and len(set(extra) & DOMAIN_HEAD_PARENTS) == 0:
            continue

        key = (parent, child)
        if key in used:
            continue

        parent_df = int(concept_doc_freq.get(parent, 0))
        child_df = int(concept_doc_freq.get(child, 0))
        df_bonus = 0.04 if parent_df >= child_df else -0.03
        child_quality = min(0.05, 0.06 * label_scores.get(child, 0.0))
        support_bonus = 0.03 if child_df >= 2 else 0.0
        score = max(0.68, min(0.84, 0.72 + df_bonus + child_quality + support_bonus))
        lexical = len(set([head]) & set(child_tokens)) / max(1, len(set([head]) | set(child_tokens)))
        out.append(
            {
                "hypernym": parent,
                "hyponym": child,
                "score": round(score, 4),
                "evidence": {
                    "method": "domain_head_parent",
                    "semantic_similarity": round(score, 4),
                    "lexical_similarity": round(lexical, 4),
                    "similarity": round(score, 4),
                    "parent_doc_freq": parent_df,
                    "child_doc_freq": child_df,
                    "modifier_tokens": extra,
                    "head_token": head,
                },
            }
        )
        used.add(key)

    out.sort(
        key=lambda edge: (
            float(edge.get("score", 0.0) or 0.0),
            int(concept_doc_freq.get(edge["hypernym"], 0)),
            int(concept_doc_freq.get(edge["hyponym"], 0)),
        ),
        reverse=True,
    )
    return out[:max_pairs]
