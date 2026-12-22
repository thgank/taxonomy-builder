from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class BackbonePlan:
    roots: tuple[str, ...]
    family_roots: dict[str, str | None]
    primary_family_by_concept: dict[str, str | None]
    root_edges: tuple[dict, ...]
