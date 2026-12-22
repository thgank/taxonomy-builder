from __future__ import annotations

from typing import Mapping

from app.pipeline.taxonomy_build.concept_normalization import (
    CONTROLLED_FAMILY_HEADS,
    canonical_tokens,
)


DEFAULT_HYPERNYM_RANKER_FEATURES: tuple[str, ...] = (
    "base_score",
    "semantic_similarity",
    "lexical_similarity",
    "cooccurrence_support",
    "parent_validity",
    "parent_doc_freq",
    "child_doc_freq",
    "df_gap",
    "token_len_gap",
    "projected_parent_outdegree",
    "family_overlap_count",
    "child_contains_parent_tokens",
    "parent_contains_child_tokens",
    "child_primary_family_root_match",
    "parent_primary_family_root_match",
    "parent_is_family_root",
    "child_is_family_root",
    "parent_is_backbone_root",
    "child_is_backbone_root",
    "same_head",
    "cross_family",
    "backbone_bridge",
    "semantic_only_risk",
    "embedding_method",
    "pair_parent_token_count",
    "pair_child_token_count",
    "pair_token_overlap_ratio",
    "pair_parent_subset_of_child",
    "pair_child_subset_of_parent",
    "pair_same_head",
    "pair_parent_single_token",
    "pair_parent_multi_token",
    "pair_parent_generic_head",
    "pair_parent_startswith_child",
    "pair_child_startswith_parent",
    "pair_modifier_gap",
    "pair_char_length_gap",
    "pair_acronym_match",
    "pair_exact_normalized_match",
    "pair_parent_is_controlled_head",
)


def _safe_ratio(numerator: float, denominator: float) -> float:
    if denominator <= 0.0:
        return 0.0
    return numerator / denominator


def _initialism(tokens: tuple[str, ...]) -> str:
    return "".join(token[0] for token in tokens if token)


def build_pair_lexical_features(parent: str, child: str) -> dict[str, float]:
    parent_tokens = canonical_tokens(parent)
    child_tokens = canonical_tokens(child)
    parent_set = set(parent_tokens)
    child_set = set(child_tokens)
    overlap_count = float(len(parent_set & child_set))
    overlap_ratio = _safe_ratio(overlap_count, float(len(parent_set | child_set)))
    parent_head = parent_tokens[-1] if parent_tokens else ""
    child_head = child_tokens[-1] if child_tokens else ""
    parent_initialism = _initialism(parent_tokens)
    child_initialism = _initialism(child_tokens)
    acronym_match = 1.0 if (
        (parent_initialism and parent_initialism == "".join(child_tokens))
        or (child_initialism and child_initialism == "".join(parent_tokens))
        or (parent_initialism and child_initialism and parent_initialism == child_initialism)
    ) else 0.0
    parent_norm = " ".join(parent_tokens)
    child_norm = " ".join(child_tokens)
    return {
        "pair_parent_token_count": float(len(parent_tokens)),
        "pair_child_token_count": float(len(child_tokens)),
        "pair_token_overlap_ratio": overlap_ratio,
        "pair_parent_subset_of_child": 1.0 if (parent_set and parent_set.issubset(child_set)) else 0.0,
        "pair_child_subset_of_parent": 1.0 if (child_set and child_set.issubset(parent_set)) else 0.0,
        "pair_same_head": 1.0 if (parent_head and parent_head == child_head) else 0.0,
        "pair_parent_single_token": 1.0 if len(parent_tokens) == 1 else 0.0,
        "pair_parent_multi_token": 1.0 if len(parent_tokens) > 1 else 0.0,
        "pair_parent_generic_head": 1.0 if (len(parent_tokens) == 1 and parent_head in CONTROLLED_FAMILY_HEADS) else 0.0,
        "pair_parent_startswith_child": 1.0 if parent_norm.startswith(child_norm) and child_norm else 0.0,
        "pair_child_startswith_parent": 1.0 if child_norm.startswith(parent_norm) and parent_norm else 0.0,
        "pair_modifier_gap": float(max(0, len(child_tokens) - len(parent_tokens))),
        "pair_char_length_gap": float(len(child_norm) - len(parent_norm)),
        "pair_acronym_match": acronym_match,
        "pair_exact_normalized_match": 1.0 if (parent_norm and parent_norm == child_norm) else 0.0,
        "pair_parent_is_controlled_head": 1.0 if parent_head in CONTROLLED_FAMILY_HEADS else 0.0,
    }


def build_ranker_feature_map(
    *,
    parent: str,
    child: str,
    base_features: Mapping[str, float | int | str] | None = None,
) -> dict[str, float]:
    numeric: dict[str, float] = {}
    if base_features:
        for key, value in base_features.items():
            if isinstance(value, bool):
                numeric[str(key)] = 1.0 if value else 0.0
            elif isinstance(value, (int, float)):
                numeric[str(key)] = float(value)
    numeric.update(build_pair_lexical_features(parent, child))
    return numeric


def vectorize_feature_map(
    feature_map: Mapping[str, float | int],
    feature_names: tuple[str, ...] | list[str],
) -> list[float]:
    return [float(feature_map.get(name, 0.0) or 0.0) for name in feature_names]
