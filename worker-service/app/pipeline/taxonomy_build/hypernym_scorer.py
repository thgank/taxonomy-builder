from __future__ import annotations

from app.pipeline.taxonomy_build.edge_scoring import TEXT_METHODS, blend_scores


def score_hypernym_candidate(
    *,
    method: str,
    base_score: float,
    features: dict[str, float | str],
    ranker_score: float | None = None,
    evidence_score: float | None = None,
    ranker_alpha: float = 0.45,
    evidence_alpha: float = 0.12,
) -> float:
    if method in TEXT_METHODS:
        return blend_scores(base_score, ranker_score, None, ranker_alpha)
    score = float(base_score)
    family_overlap = float(features.get("family_overlap_count", 0.0) or 0.0)
    child_contains_parent = float(features.get("child_contains_parent_tokens", 0.0) or 0.0)
    parent_contains_child = float(features.get("parent_contains_child_tokens", 0.0) or 0.0)
    child_root_match = float(features.get("child_primary_family_root_match", 0.0) or 0.0)
    parent_is_family_root = float(features.get("parent_is_family_root", 0.0) or 0.0)
    backbone_bridge = float(features.get("backbone_bridge", 0.0) or 0.0)
    cross_family = float(features.get("cross_family", 0.0) or 0.0)
    semantic_only_risk = float(features.get("semantic_only_risk", 0.0) or 0.0)
    same_head = float(features.get("same_head", 0.0) or 0.0)

    score += 0.05 * min(2.0, family_overlap)
    score += 0.07 * child_contains_parent
    score -= 0.18 * parent_contains_child
    score += 0.09 * child_root_match
    score += 0.03 * parent_is_family_root
    score += 0.04 * backbone_bridge
    score += 0.03 * same_head
    score -= 0.10 * cross_family
    if method.startswith("embedding_"):
        score -= 0.12 * semantic_only_risk
        if family_overlap <= 0.0 and child_root_match <= 0.0 and backbone_bridge <= 0.0:
            score -= 0.06
    score = max(0.0, min(1.0, score))
    return blend_scores(
        base_score=score,
        ranker_score=ranker_score,
        evidence_score=evidence_score,
        ranker_alpha=ranker_alpha,
        evidence_alpha=evidence_alpha,
    )
