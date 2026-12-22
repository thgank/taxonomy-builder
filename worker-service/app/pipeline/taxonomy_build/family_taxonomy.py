from __future__ import annotations

from app.pipeline.taxonomy_build.edge_scoring import edge_method
from app.pipeline.taxonomy_text import tokenize


EMBEDDING_METHODS = {
    "embedding_clustering",
    "embedding_clustering_secondary_parent",
    "embedding_clustering_relaxed",
}


def family_overlap(ctx, parent: str, child: str) -> tuple[str, ...]:
    parent_families = set(getattr(ctx, "family_map", {}).get(parent, ()))
    child_families = set(getattr(ctx, "family_map", {}).get(child, ()))
    return tuple(sorted(parent_families & child_families))


def is_family_compatible(ctx, parent: str, child: str) -> bool:
    if parent == child:
        return False
    overlap = family_overlap(ctx, parent, child)
    if overlap:
        return True
    primary = getattr(ctx, "primary_family_by_concept", {})
    family_roots = getattr(ctx, "family_roots", {})
    child_primary = primary.get(child)
    parent_primary = primary.get(parent)
    if child_primary and family_roots.get(child_primary) == parent:
        return True
    if parent_primary and family_roots.get(parent_primary) == child:
        return True
    if parent in getattr(ctx, "backbone_roots", ()):
        child_families = set(getattr(ctx, "family_map", {}).get(child, ()))
        if parent in child_families:
            return True
    if child in getattr(ctx, "backbone_roots", ()):
        parent_families = set(getattr(ctx, "family_map", {}).get(parent, ()))
        if child in parent_families:
            return True
    return False


def filter_family_compatible_edges(ctx, pairs: list[dict]) -> list[dict]:
    if not pairs:
        return []
    kept: list[dict] = []
    for edge in pairs:
        parent = str(edge.get("hypernym", "") or "")
        child = str(edge.get("hyponym", "") or "")
        method = edge_method(edge)
        if method in EMBEDDING_METHODS and _embedding_edge_has_semantic_support(ctx, edge, parent, child):
            kept.append(edge)
            continue
        if is_family_compatible(ctx, parent, child):
            kept.append(edge)
    return kept


def _embedding_edge_has_semantic_support(ctx, edge: dict, parent: str, child: str) -> bool:
    if not parent or not child or parent == child:
        return False
    evidence = edge.get("evidence", {}) if isinstance(edge.get("evidence", {}), dict) else {}
    similarity = float(
        evidence.get("cosine_similarity")
        or evidence.get("semantic_similarity")
        or edge.get("score", 0.0)
        or 0.0
    )
    if similarity >= 0.70:
        return True
    parent_families = set(getattr(ctx, "family_map", {}).get(parent, ()))
    child_families = set(getattr(ctx, "family_map", {}).get(child, ()))
    if not parent_families and not child_families and similarity >= 0.58:
        return True
    pt = set(tokenize(parent))
    ct = set(tokenize(child))
    lexical_overlap = len(pt & ct) / max(1, len(pt | ct))
    return lexical_overlap >= 0.20 and similarity >= 0.56
