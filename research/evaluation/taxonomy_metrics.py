from __future__ import annotations

from collections import Counter, defaultdict, deque
from typing import Iterable

from research.preprocessing.clean_text import tokenize_words


def taxonomy_graph_metrics(nodes: Iterable[str], edges: Iterable[tuple[str, str]]) -> dict[str, float | int]:
    nodes = set(nodes)
    edges = [(parent, child) for parent, child in edges if parent and child and parent != child]
    connected = {label for edge in edges for label in edge}
    components = _components(nodes, edges)
    nontrivial = [component for component in components if len(component) > 1]
    largest = max((len(component) for component in components), default=0)
    outdegree = Counter(parent for parent, _child in edges)
    branching_values = list(outdegree.values())
    return {
        "node_count": len(nodes),
        "edge_count": len(edges),
        "coverage": len(connected) / max(1, len(nodes)),
        "connected_concept_count": len(connected),
        "disconnected_concept_count": len(nodes - connected),
        "component_count": len(components),
        "nontrivial_component_count": len(nontrivial),
        "largest_component_ratio": largest / max(1, len(nodes)),
        "hubness": float(max(branching_values, default=0)),
        "avg_branching_factor": float(sum(branching_values) / max(1, len(branching_values))),
        "max_depth": _max_depth(edges),
        "parent_child_consistency": parent_child_consistency(edges),
    }


def parent_child_consistency(edges: Iterable[tuple[str, str]]) -> float:
    scores: list[float] = []
    for parent, child in edges:
        parent_tokens = set(tokenize_words(parent, remove_stopwords=False))
        child_tokens = set(tokenize_words(child, remove_stopwords=False))
        if not parent_tokens or not child_tokens:
            continue
        overlap = len(parent_tokens & child_tokens) / len(parent_tokens)
        broader = 1.0 if len(parent_tokens) <= len(child_tokens) else 0.4
        scores.append(min(1.0, (0.7 * overlap) + (0.3 * broader)))
    return float(sum(scores) / len(scores)) if scores else 0.0


def _components(nodes: set[str], edges: list[tuple[str, str]]) -> list[set[str]]:
    graph: dict[str, set[str]] = defaultdict(set)
    for parent, child in edges:
        graph[parent].add(child)
        graph[child].add(parent)
    seen: set[str] = set()
    out: list[set[str]] = []
    for node in nodes:
        if node in seen:
            continue
        queue = deque([node])
        seen.add(node)
        component: set[str] = set()
        while queue:
            current = queue.popleft()
            component.add(current)
            for nxt in graph[current]:
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append(nxt)
        out.append(component)
    return out


def _max_depth(edges: list[tuple[str, str]]) -> int:
    children_by_parent: dict[str, list[str]] = defaultdict(list)
    children: set[str] = set()
    for parent, child in edges:
        children_by_parent[parent].append(child)
        children.add(child)
    roots = [parent for parent in children_by_parent if parent not in children]
    max_depth = 0
    for root in roots:
        queue = deque([(root, 0)])
        seen: set[str] = set()
        while queue:
            node, depth = queue.popleft()
            if node in seen:
                continue
            seen.add(node)
            max_depth = max(max_depth, depth)
            for child in children_by_parent.get(node, ()):
                queue.append((child, depth + 1))
    return max_depth
