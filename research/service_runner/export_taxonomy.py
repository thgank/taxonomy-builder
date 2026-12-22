from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def normalize_taxonomy_export(export: dict[str, Any]) -> dict[str, Any]:
    nodes_raw = export.get("nodes") or []
    edges_raw = export.get("edges") or []
    id_to_label = {
        str(node.get("id")): str(node.get("label") or node.get("canonical") or node.get("name"))
        for node in nodes_raw
    }
    nodes = [label for label in id_to_label.values() if label]
    edges: list[tuple[str, str]] = []
    for edge in edges_raw:
        parent = _edge_label(edge.get("parent"), id_to_label)
        child = _edge_label(edge.get("child"), id_to_label)
        if parent and child:
            edges.append((parent, child))
    return {"nodes": nodes, "edges": edges}


def load_normalized_taxonomy(path: str | Path) -> dict[str, Any]:
    return normalize_taxonomy_export(json.loads(Path(path).read_text(encoding="utf-8")))


def _edge_label(value: Any, id_to_label: dict[str, str]) -> str:
    if isinstance(value, dict):
        return str(value.get("label") or value.get("canonical") or value.get("name") or "")
    return id_to_label.get(str(value), str(value) if value else "")

