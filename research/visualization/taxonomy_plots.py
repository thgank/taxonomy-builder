from __future__ import annotations

from collections import defaultdict, deque
from pathlib import Path
import textwrap

import numpy as np

from research.visualization._matplotlib import ensure_parent, pyplot


def plot_dendrogram(linkage_matrix: np.ndarray, output_path: str | Path, *, title: str = "Dendrogram") -> None:
    from scipy.cluster.hierarchy import dendrogram

    plt = pyplot()
    fig, ax = plt.subplots(figsize=(9, 5))
    dendrogram(linkage_matrix, no_labels=True, ax=ax)
    ax.set_title(title)
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)


def plot_taxonomy_tree(edges: list[tuple[str, str]], output_path: str | Path, *, title: str = "Taxonomy Tree") -> None:
    _plot_taxonomy_tree_impl(edges, output_path, title=title, max_leaf_children_per_parent=None)


def plot_taxonomy_tree_paper(
    edges: list[tuple[str, str]],
    output_path: str | Path,
    *,
    title: str = "Taxonomy Tree (Simplified)",
    max_leaf_children_per_parent: int = 3,
) -> None:
    _plot_taxonomy_tree_impl(
        edges,
        output_path,
        title=title,
        max_leaf_children_per_parent=max_leaf_children_per_parent,
    )


def _plot_taxonomy_tree_impl(
    edges: list[tuple[str, str]],
    output_path: str | Path,
    *,
    title: str,
    max_leaf_children_per_parent: int | None,
) -> None:
    plt = pyplot()
    import networkx as nx

    if max_leaf_children_per_parent is not None:
        edges = _simplify_leaf_band(edges, max_children_per_parent=max_leaf_children_per_parent)

    graph = nx.DiGraph()
    graph.add_edges_from(edges)

    depths = _node_depths(edges)
    primary_parent = _primary_parent_map(graph, depths)
    pos = _hierarchy_layout(graph, depths, primary_parent)
    max_depth = max(depths.values(), default=0)
    level_count = max_depth + 1
    leaf_count = max(1, sum(1 for node in graph.nodes if graph.out_degree(node) == 0))
    fig_width = max(16, min(28, 0.62 * leaf_count + 8))
    fig_height = max(7, 2.8 * level_count)
    fig, ax = plt.subplots(figsize=(fig_width, fig_height))

    node_colors = [_depth_color(depths.get(node, 0)) for node in graph.nodes]
    node_sizes = [
        max(520, 980 - 150 * depths.get(node, 0)) + 90 * graph.out_degree(node) + 40 * graph.in_degree(node)
        for node in graph.nodes
    ]
    primary_edges = [(parent, child) for child, parent in primary_parent.items() if parent is not None]
    primary_edge_set = set(primary_edges)
    secondary_edges = [edge for edge in graph.edges if edge not in primary_edge_set]
    nx.draw_networkx_nodes(
        graph,
        pos,
        node_size=node_sizes,
        node_color=node_colors,
        edgecolors="#8d99ae",
        linewidths=0.8,
        ax=ax,
    )
    if secondary_edges:
        nx.draw_networkx_edges(
            graph,
            pos,
            edgelist=secondary_edges,
            arrows=True,
            arrowstyle="-|>",
            arrowsize=11,
            width=0.9,
            style="dashed",
            edge_color="#94a3b8",
            alpha=0.35,
            min_source_margin=12,
            min_target_margin=10,
            ax=ax,
        )
    if primary_edges:
        nx.draw_networkx_edges(
            graph,
            pos,
            edgelist=primary_edges,
            arrows=True,
            arrowstyle="-|>",
            arrowsize=15,
            width=1.5,
            edge_color="#4a4e69",
            alpha=0.82,
            min_source_margin=12,
            min_target_margin=10,
            ax=ax,
        )
    _draw_taxonomy_labels(ax, pos, depths)

    ax.set_title(title)
    ax.axis("off")
    ax.margins(x=0.08, y=0.18)
    if pos:
        max_abs_x = max(abs(x) for x, _ in pos.values()) or 1.0
        min_y = min(y for _, y in pos.values())
        max_y = max(y for _, y in pos.values())
        ax.set_xlim(-max_abs_x * 1.12, max_abs_x * 1.12)
        ax.set_ylim(min_y - 1.05, max_y + 0.9)
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)


def plot_depth_distribution(edges: list[tuple[str, str]], output_path: str | Path) -> None:
    plt = pyplot()
    depths = _node_depths(edges)
    values = list(depths.values()) or [0]
    fig, ax = plt.subplots(figsize=(6, 4))
    ax.hist(values, bins=range(0, max(values) + 2), color="#6d597a", align="left")
    ax.set_title("Hierarchy Depth Distribution")
    ax.set_xlabel("Depth")
    ax.set_ylabel("Nodes")
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)


def _node_depths(edges: list[tuple[str, str]]) -> dict[str, int]:
    children_by_parent: dict[str, list[str]] = defaultdict(list)
    children: set[str] = set()
    nodes: set[str] = set()
    for parent, child in edges:
        children_by_parent[parent].append(child)
        children.add(child)
        nodes.update([parent, child])
    roots = [node for node in nodes if node not in children] or list(nodes)
    depths = {root: 0 for root in roots}
    queue = deque((root, 0) for root in roots)
    while queue:
        node, depth = queue.popleft()
        for child in children_by_parent.get(node, ()):
            if child not in depths or depth + 1 < depths[child]:
                depths[child] = depth + 1
                queue.append((child, depth + 1))
    return depths


def _simplify_leaf_band(edges: list[tuple[str, str]], *, max_children_per_parent: int = 3) -> list[tuple[str, str]]:
    depths = _node_depths(edges)
    if not depths:
        return edges
    max_depth = max(depths.values(), default=0)
    if max_depth < 2:
        return edges

    children_by_parent: dict[str, list[str]] = defaultdict(list)
    retained: list[tuple[str, str]] = []
    for parent, child in edges:
        if depths.get(parent) == max_depth:
            continue
        if depths.get(child) == max_depth:
            children_by_parent[parent].append(child)
        else:
            retained.append((parent, child))

    for parent, children in children_by_parent.items():
        ordered = sorted(children, key=lambda child: (len(child), child))
        keep = ordered[:max_children_per_parent]
        retained.extend((parent, child) for child in keep)
        omitted_count = len(ordered) - len(keep)
        if omitted_count > 0:
            retained.append((parent, f"+{omitted_count} more"))

    return retained


def _primary_parent_map(graph, depths: dict[str, int]) -> dict[str, str | None]:
    primary_parent: dict[str, str | None] = {}
    for node in graph.nodes:
        parents = list(graph.predecessors(node))
        if not parents:
            primary_parent[node] = None
            continue
        parents.sort(key=lambda parent: (depths.get(parent, 10**6), -graph.out_degree(parent), parent))
        primary_parent[node] = parents[0]
    return primary_parent


def _hierarchy_layout(
    graph,
    depths: dict[str, int],
    primary_parent: dict[str, str | None] | None = None,
) -> dict[str, tuple[float, float]]:
    if not graph.nodes:
        return {}

    positions: dict[str, tuple[float, float]] = {}
    primary_parent = primary_parent or _primary_parent_map(graph, depths)
    children_by_parent: dict[str, list[str]] = defaultdict(list)
    for node, parent in primary_parent.items():
        if parent is not None:
            children_by_parent[parent].append(node)

    roots = sorted(node for node, parent in primary_parent.items() if parent is None)
    leaf_spacing = 2.35
    root_spacing = 1.8
    cursor = 0.0

    def assign(node: str) -> float:
        nonlocal cursor
        children = sorted(
            children_by_parent.get(node, []),
            key=lambda child: (depths.get(child, 10**6), -graph.out_degree(child), child),
        )
        if not children:
            x = cursor
            positions[node] = (x, float(-depths.get(node, 0)))
            cursor += leaf_spacing
            return x
        child_xs = [assign(child) for child in children]
        x = float(np.mean(child_xs))
        positions[node] = (x, float(-depths.get(node, 0)))
        return x

    for index, root in enumerate(roots):
        if index > 0:
            cursor += root_spacing
        assign(root)

    for node in graph.nodes:
        if node not in positions:
            positions[node] = (cursor, float(-depths.get(node, 0)))
            cursor += leaf_spacing

    if positions:
        min_x = min(x for x, _ in positions.values())
        max_x = max(x for x, _ in positions.values())
        center = (min_x + max_x) / 2
        positions = {node: (x - center, y) for node, (x, y) in positions.items()}
    return positions


def _wrap_taxonomy_label(label: str, *, width: int = 16, max_lines: int = 3) -> str:
    if label.startswith("+") and label.endswith(" more"):
        return label
    words = label.split()
    if not words:
        return label
    wrapped = textwrap.wrap(label, width=width, break_long_words=False, break_on_hyphens=False)
    if len(wrapped) <= max_lines:
        return "\n".join(wrapped)
    head = wrapped[: max_lines - 1]
    tail = " ".join(wrapped[max_lines - 1 :])
    tail = textwrap.shorten(tail, width=width, placeholder="...")
    return "\n".join([*head, tail])


def _depth_color(depth: int) -> str:
    palette = {
        0: "#cfe8ff",
        1: "#d8f3dc",
        2: "#fef3c7",
        3: "#f8d5c0",
    }
    return palette.get(depth, "#e9ecef")


def _draw_taxonomy_labels(ax, pos: dict[str, tuple[float, float]], depths: dict[str, int]) -> None:
    max_depth = max(depths.values(), default=0)
    leaf_count = sum(1 for depth in depths.values() if depth == max_depth)
    for node, (x, y) in pos.items():
        depth = depths.get(node, 0)
        is_leaf_band = depth == max_depth and max_depth >= 2
        label = _wrap_taxonomy_label(node, width=14 if depth <= 1 else 10, max_lines=3 if depth >= 2 else 3)
        font_size = 7.0 if depth == 0 else 6.1 if depth == 1 else 4.6
        if is_leaf_band:
            if leaf_count <= 32:
                ax.text(x, y, label, fontsize=font_size, ha="center", va="center")
            else:
                ax.text(
                    x,
                    y - 0.42,
                    label,
                    fontsize=font_size,
                    ha="center",
                    va="top",
                    rotation=28,
                    rotation_mode="anchor",
                    bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.88, "pad": 0.15},
                )
        else:
            ax.text(x, y, label, fontsize=font_size, ha="center", va="center", fontweight="medium")
