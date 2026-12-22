from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable
from itertools import combinations

from app.pipeline.taxonomy_build.edge_filters import parent_validity_score
from app.pipeline.taxonomy_build.graph_metrics import edge_key

TOKEN_RE = re.compile(r"[^\W_]+", re.UNICODE)


def edge_rank_score(edge: dict, concept_doc_freq: dict[str, int]) -> float:
    parent = edge["hypernym"]
    child = edge["hyponym"]
    base = float(edge.get("score", 0.0))
    pt = TOKEN_RE.findall(parent.lower())
    ct = TOKEN_RE.findall(child.lower())
    score = base
    score += 0.10 * parent_validity_score(parent, concept_doc_freq)
    if len(pt) <= len(ct):
        score += 0.05
    else:
        score -= 0.03
    score += 0.02 * min(5, concept_doc_freq.get(parent, 0))
    score -= 0.01 * max(0, concept_doc_freq.get(child, 0) - concept_doc_freq.get(parent, 0))
    return score


def method_weight(method: str) -> float:
    m = (method or "").lower()
    if m == "embedding_clustering":
        return 0.64
    if m == "embedding_clustering_secondary_parent":
        return 0.60
    if m == "embedding_clustering_relaxed":
        return 0.56
    if m == "component_bridge":
        return 0.58
    if m == "orphan_safe_link":
        return 0.55
    return 0.60


def collapse_bidirectional_pairs(pairs: list[dict], concept_doc_freq: dict[str, int]) -> list[dict]:
    by_key: dict[tuple[str, str], dict] = {(p["hypernym"], p["hyponym"]): p for p in pairs}
    visited: set[tuple[str, str]] = set()
    out: list[dict] = []
    for key, edge in by_key.items():
        if key in visited:
            continue
        a, b = key
        rev_key = (b, a)
        if rev_key not in by_key:
            out.append(edge)
            visited.add(key)
            continue
        rev = by_key[rev_key]
        keep = edge if edge_rank_score(edge, concept_doc_freq) >= edge_rank_score(rev, concept_doc_freq) else rev
        out.append(keep)
        visited.add(key)
        visited.add(rev_key)
    return out


def compute_pair_cooccurrence(chunks: Iterable[set[str]]) -> dict[tuple[str, str], float]:
    """`chunks` holds the concepts mentioned in every chunk. The most frequent pair gets about 1."""
    seen: Counter[str] = Counter()
    together: Counter[tuple[str, str]] = Counter()
    for labels in chunks:
        seen.update(labels)
        together.update(combinations(sorted(labels), 2))
    if not together:
        return {}
    most = max(together.values())
    support: dict[tuple[str, str], float] = {}
    for (a, b), count in together.items():
        discount = 1.0 / (1.0 + 0.02 * max(seen[a] + seen[b] - 4, 0))
        support[a, b] = support[b, a] = count / most * discount
    return support


def connectivity_critical_edge_keys(
    pairs: list[dict],
    concept_labels: list[str],
    concept_doc_freq: dict[str, int],
) -> set[tuple[str, str]]:
    nodes = list(dict.fromkeys(concept_labels))
    if not nodes or not pairs:
        return set()
    parent: dict[str, str] = {n: n for n in nodes}
    rank: dict[str, int] = {n: 0 for n in nodes}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> bool:
        ra = find(a)
        rb = find(b)
        if ra == rb:
            return False
        if rank[ra] < rank[rb]:
            parent[ra] = rb
        elif rank[ra] > rank[rb]:
            parent[rb] = ra
        else:
            parent[rb] = ra
            rank[ra] += 1
        return True

    ranked = sorted(pairs, key=lambda e: edge_rank_score(e, concept_doc_freq), reverse=True)
    critical: set[tuple[str, str]] = set()
    for e in ranked:
        p = e["hypernym"]
        c = e["hyponym"]
        if p not in parent:
            parent[p] = p
            rank[p] = 0
        if c not in parent:
            parent[c] = c
            rank[c] = 0
        if union(p, c):
            critical.add(edge_key(e))
    return critical


def cap_protected_edge_keys_by_parent(
    pairs: list[dict],
    protected_edge_keys: set[tuple[str, str]],
    concept_doc_freq: dict[str, int],
    max_per_parent: int,
) -> set[tuple[str, str]]:
    if not protected_edge_keys:
        return set()
    if max_per_parent <= 0:
        return set()

    grouped: dict[str, list[dict]] = defaultdict(list)
    for edge in pairs:
        key = edge_key(edge)
        if key in protected_edge_keys:
            grouped[edge["hypernym"]].append(edge)

    capped: set[tuple[str, str]] = set()
    for parent_edges in grouped.values():
        ranked = sorted(
            parent_edges,
            key=lambda e: edge_rank_score(e, concept_doc_freq),
            reverse=True,
        )
        for edge in ranked[:max_per_parent]:
            capped.add(edge_key(edge))
    return capped


def limit_parent_hubness(
    pairs: list[dict],
    concept_doc_freq: dict[str, int],
    max_children_per_parent: int,
    protected_edge_keys: set[tuple[str, str]] | None = None,
) -> list[dict]:
    if not pairs:
        return []
    if protected_edge_keys is None:
        protected_edge_keys = set()
    grouped: dict[str, list[dict]] = defaultdict(list)
    for p in pairs:
        grouped[p["hypernym"]].append(p)

    capped: list[dict] = []
    hard_cap = max(2, min(max_children_per_parent, 5))
    for parent, edges in grouped.items():
        if len(edges) <= hard_cap:
            capped.extend(edges)
            continue
        edges_sorted = sorted(edges, key=lambda e: edge_rank_score(e, concept_doc_freq), reverse=True)
        protected = [e for e in edges_sorted if edge_key(e) in protected_edge_keys]
        protected_keys = {edge_key(e) for e in protected}
        regular = [e for e in edges_sorted if edge_key(e) not in protected_keys]
        keep_regular = regular[: max(0, hard_cap - len(protected))]
        capped.extend(protected + keep_regular)
    return capped
