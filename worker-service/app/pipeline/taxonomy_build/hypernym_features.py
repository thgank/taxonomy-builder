from __future__ import annotations


def build_hypernym_features(
    ctx,
    parent: str,
    child: str,
    *,
    method: str,
    semantic: float,
    lexical: float,
    cooc: float,
) -> dict[str, float]:
    metadata = getattr(ctx, "concept_metadata", {})
    primary_families = getattr(ctx, "primary_family_by_concept", {})
    family_map = getattr(ctx, "family_map", {})
    family_roots = getattr(ctx, "family_roots", {})
    backbone_roots = set(getattr(ctx, "backbone_roots", ()))

    parent_meta = metadata.get(parent)
    child_meta = metadata.get(child)
    parent_families = set(family_map.get(parent, ()))
    child_families = set(family_map.get(child, ()))
    overlap = parent_families & child_families
    parent_tokens = set(parent_meta.tokens) if parent_meta else set()
    child_tokens = set(child_meta.tokens) if child_meta else set()
    child_contains_parent = 1.0 if (parent_tokens and parent_tokens.issubset(child_tokens)) else 0.0
    parent_contains_child = 1.0 if (child_tokens and child_tokens.issubset(parent_tokens)) else 0.0
    child_primary = primary_families.get(child)
    parent_primary = primary_families.get(parent)
    parent_is_family_root = 1.0 if any(root == parent for root in family_roots.values()) else 0.0
    child_is_family_root = 1.0 if any(root == child for root in family_roots.values()) else 0.0
    child_root_match = 1.0 if child_primary and family_roots.get(child_primary) == parent else 0.0
    parent_root_match = 1.0 if parent_primary and family_roots.get(parent_primary) == child else 0.0
    same_head = 1.0 if parent_meta and child_meta and parent_meta.head == child_meta.head else 0.0
    backbone_bridge = 1.0 if parent in backbone_roots and bool(child_families) else 0.0
    cross_family = 1.0 if (parent_families and child_families and not overlap) else 0.0
    semantic_only_risk = 1.0 if (semantic >= 0.65 and lexical <= 0.08 and cooc < 0.01 and not overlap) else 0.0
    return {
        "family_overlap_count": float(len(overlap)),
        "child_contains_parent_tokens": child_contains_parent,
        "parent_contains_child_tokens": parent_contains_child,
        "child_primary_family_root_match": child_root_match,
        "parent_primary_family_root_match": parent_root_match,
        "parent_is_family_root": parent_is_family_root,
        "child_is_family_root": child_is_family_root,
        "parent_is_backbone_root": 1.0 if parent in backbone_roots else 0.0,
        "child_is_backbone_root": 1.0 if child in backbone_roots else 0.0,
        "same_head": same_head,
        "cross_family": cross_family,
        "backbone_bridge": backbone_bridge,
        "semantic_only_risk": semantic_only_risk,
        "embedding_method": 1.0 if method.startswith("embedding_") else 0.0,
    }
