from __future__ import annotations

from app.pipeline.taxonomy_build.family_taxonomy import family_overlap, is_family_compatible


def family_compatibility_score(ctx, parent: str, child: str) -> float:
    if is_family_compatible(ctx, parent, child):
        overlap = family_overlap(ctx, parent, child)
        if overlap:
            return min(1.0, 0.6 + (0.2 * len(overlap)))
        return 0.72
    return 0.0


def allow_cross_family_edge(
    ctx,
    parent: str,
    child: str,
    *,
    method: str,
    score: float,
    features: dict | None = None,
    ranker_score: float | None = None,
) -> bool:
    compatibility = family_compatibility_score(ctx, parent, child)
    if compatibility > 0.0:
        return True
    features = features or {}
    normalized_method = str(method or "").strip().lower()
    strong_lexical_repair = (
        normalized_method in {"component_bridge", "connectivity_repair_fallback", "orphan_safe_link"}
        and float(features.get("child_contains_parent_tokens", 0.0) or 0.0) > 0.0
        and float(features.get("lexical_similarity", 0.0) or 0.0) >= 0.45
        and float(features.get("semantic_similarity", 0.0) or 0.0) >= 0.72
        and score >= 0.72
        and (ranker_score is None or float(ranker_score) >= 0.70)
    )
    if strong_lexical_repair:
        return True
    backbone_roots = set(getattr(ctx, "backbone_roots", ()))
    child_families = set(getattr(ctx, "family_map", {}).get(child, ()))
    if parent in backbone_roots and child_families and score >= 0.62:
        return True
    if normalized_method in {"backbone_root", "family_backbone"} and score >= 0.60:
        return True
    if (
        normalized_method == "llm_cluster_plan"
        and score >= 0.72
        and float(features.get("llm_decision_accept", 0.0) or 0.0) >= 1.0
        and float(features.get("llm_confidence", score) or score) >= 0.72
        and (
            not bool(getattr(ctx.settings, "stage_c_llm_validate_planned_edges_enabled", True))
            or float(features.get("stage_c_llm_validated", 0.0) or 0.0) >= 1.0
        )
    ):
        return True
    return False


def backbone_seed_priority(ctx, edge: dict) -> float:
    parent = str(edge.get("hypernym", "") or "")
    child = str(edge.get("hyponym", "") or "")
    method = str((edge.get("evidence", {}) or {}).get("method") or "")
    bonus = 0.0
    if method in {"backbone_root", "family_backbone"}:
        bonus += 0.20
    bonus += 0.08 * family_compatibility_score(ctx, parent, child)
    return bonus


def low_trust_repair_profile(ctx, parent: str, child: str, features: dict) -> dict[str, float | bool]:
    family_score = family_compatibility_score(ctx, parent, child)
    lexical = float(features.get("lexical_similarity", 0.0) or 0.0)
    semantic = float(features.get("semantic_similarity", 0.0) or 0.0)
    cooc = float(features.get("cooccurrence_support", 0.0) or 0.0)
    same_head = float(features.get("same_head", 0.0) or 0.0) > 0.0
    child_contains_parent = float(features.get("child_contains_parent_tokens", 0.0) or 0.0) > 0.0
    child_root_match = float(features.get("child_primary_family_root_match", 0.0) or 0.0) > 0.0
    backbone_bridge = float(features.get("backbone_bridge", 0.0) or 0.0) > 0.0
    parent_is_backbone_root = float(features.get("parent_is_backbone_root", 0.0) or 0.0) > 0.0
    family_support = family_score >= 0.72
    structural_signal = (
        same_head
        or child_contains_parent
        or child_root_match
        or (family_support and lexical >= 0.12)
    )
    lexical_support = lexical >= 0.18 or cooc >= 0.006
    anchor_safe = structural_signal or (family_support and lexical >= 0.18 and semantic >= 0.50)
    bridge_safe = (
        structural_signal
        or lexical_support
        or (family_support and semantic >= 0.60)
        or (backbone_bridge and lexical >= 0.12)
    )
    return {
        "family_score": family_score,
        "lexical": lexical,
        "semantic": semantic,
        "cooccurrence": cooc,
        "family_support": family_support,
        "structural_signal": structural_signal,
        "lexical_support": lexical_support,
        "anchor_safe": anchor_safe,
        "bridge_safe": bridge_safe,
        "same_head": same_head,
        "child_contains_parent": child_contains_parent,
        "child_root_match": child_root_match,
        "backbone_bridge": backbone_bridge,
        "parent_is_backbone_root": parent_is_backbone_root,
    }


def allow_low_trust_repair_edge(
    ctx,
    *,
    parent: str,
    child: str,
    method: str,
    features: dict,
    ranker_score: float | None,
) -> tuple[bool, str | None]:
    if not bool(getattr(ctx.settings, "enable_hypernym_ranker", False)):
        return True, None

    normalized_method = str(method or "").strip().lower()
    if normalized_method not in {
        "component_anchor_bridge",
        "component_bridge",
        "connectivity_repair_fallback",
        "orphan_safe_link",
    }:
        return True, None

    profile = low_trust_repair_profile(ctx, parent, child, features)
    ranker = float(ranker_score) if ranker_score is not None else None
    base_floor = float(getattr(ctx.settings, "hypernym_ranker_min_score", 0.60) or 0.60)

    if normalized_method == "component_anchor_bridge":
        if not bool(profile["anchor_safe"]):
            return False, "low_trust_anchor_signal"
        floor = max(base_floor + (0.02 if bool(profile["structural_signal"]) else 0.06), 0.62)
        if ranker is None or ranker < floor:
            return False, "low_trust_ranker_gate"
        if float(profile["semantic"]) < 0.42 and float(profile["lexical"]) < 0.18:
            return False, "low_trust_anchor_signal"
        return True, None

    if normalized_method == "component_bridge":
        if not bool(profile["bridge_safe"]):
            if (
                float(profile["semantic"]) >= 0.72
                and ranker is not None
                and ranker >= 0.82
                and not bool(profile["parent_is_backbone_root"])
            ):
                return True, None
            return False, "low_trust_bridge_signal"
        floor = max(base_floor + (0.02 if bool(profile["structural_signal"]) else 0.06), 0.62)
        if ranker is None or ranker < floor:
            return False, "low_trust_ranker_gate"
        return True, None

    if bool(profile["structural_signal"]):
        floor = max(base_floor + 0.02, 0.62)
    elif bool(profile["lexical_support"]) or bool(profile["family_support"]):
        floor = max(base_floor + 0.06, 0.66)
    elif (
        float(profile["semantic"]) >= 0.64
        and ranker is not None
        and ranker >= 0.80
        and not bool(profile["parent_is_backbone_root"])
    ):
        return True, None
    else:
        return False, "low_trust_repair_signal"

    if ranker is None or ranker < floor:
        return False, "low_trust_ranker_gate"
    return True, None
