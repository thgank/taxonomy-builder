from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Any

from app.db import Concept
from app.pipeline.term_extraction_cleaning import concept_quality_flags
from app.pipeline.taxonomy_text import is_low_quality_label, tokenize


LABEL_TO_PARENT = {
    "ai feedback": "feedback method",
    "alpaca flan": "instruction tuning resource",
    "answering system": "instruction task",
    "api calls": "tool use",
    "arithmetic reasoning": "reasoning task",
    "augmented generation": "retrieval method",
    "big bench": "evaluation benchmark",
    "binomial coefficient": "reasoning task",
    "civil rights": "safety topic",
    "clean subset": "training data artifact",
    "context distillation": "fine tuning method",
    "contrastive learning": "fine tuning method",
    "creative writing": "instruction task",
    "demographic groups": "safety topic",
    "external calculator": "tool use",
    "free response": "instruction task",
    "knowledge intensive": "retrieval method",
    "less harmful": "safety topic",
    "llama": "model family",
    "math word": "reasoning task",
    "nlp datasets": "language resource",
    "paraphrase identification": "evaluation benchmark",
    "perspective api": "evaluation benchmark",
    "public nlp": "language resource",
    "red team": "safety topic",
    "red teaming": "safety topic",
    "retrieval augmented": "retrieval method",
    "retrieved passages": "retrieval method",
    "rl fine": "fine tuning method",
    "rlhf": "fine tuning method",
    "safety": "safety topic",
    "sentence completion": "evaluation benchmark",
    "sexual content": "safety topic",
    "source code": "tool use",
    "symbol mapping": "reasoning task",
    "task instruction": "instruction task",
    "training mixture": "training data artifact",
    "trivia qa": "evaluation benchmark",
    "turing nlg": "model family",
    "use cases": "instruction task",
    "word embeddings": "language resource",
    "word problem": "reasoning task",
}

NOISE_LABELS = {
    "coin still",
    "getting caught",
    "high school",
    "label",
    "most likely",
    "out tasks",
    "shot few",
    "significantly better",
    "step missing",
    "tennis balls",
    "url https",
}


def apply_synthetic_parent_induction(ctx, state) -> dict[str, Any]:
    if not bool(getattr(ctx.settings, "synthetic_parent_induction_enabled", False)):
        return {"enabled": False, "added_edges": 0, "created_parents": 0}

    original_edges = list(state.unique_pairs)
    connected = _connected_labels(state.unique_pairs)
    existing_edges = {
        (str(edge.get("hypernym", "") or ""), str(edge.get("hyponym", "") or ""))
        for edge in state.unique_pairs
    }
    orphan_labels = [
        label
        for label in getattr(ctx, "concept_labels", ())
        if label not in connected
    ]
    clusters = _classify_orphans(ctx, orphan_labels)
    min_children = max(1, int(getattr(ctx.settings, "synthetic_parent_min_children", 2) or 2))
    max_parents = max(0, int(getattr(ctx.settings, "synthetic_parent_max_parents", 8) or 8))
    max_children = max(
        1,
        int(getattr(ctx.settings, "synthetic_parent_max_children_per_parent", 6) or 6),
    )
    if max_parents <= 0:
        return {"enabled": True, "added_edges": 0, "created_parents": 0, "clusters": 0}

    ranked_clusters = sorted(
        (
            (parent, _rank_children(ctx, children)[:max_children])
            for parent, children in clusters.items()
            if len(children) >= min_children
        ),
        key=lambda item: (
            len(item[1]),
            max((_doc_freq(ctx, label) for label in item[1]), default=0),
            item[0],
        ),
        reverse=True,
    )[:max_parents]

    created_parents = 0
    added_edges = 0
    synthetic_parent_labels: list[str] = []
    examples: list[dict[str, Any]] = []
    for parent_label, children in ranked_clusters:
        parent, created = _ensure_parent_concept(ctx, parent_label, children)
        if created:
            created_parents += 1
        synthetic_parent_labels.append(parent_label)
        for child_label in children:
            key = (parent_label, child_label)
            if key in existing_edges:
                continue
            child = ctx.concept_map.get(child_label)
            if child is None:
                continue
            score = _edge_score(ctx, child_label)
            edge = {
                "hypernym": parent_label,
                "hyponym": child_label,
                "score": score,
                "evidence": {
                    "method": "synthetic_parent_induction",
                    "synthetic_parent": {
                        "parent_created": created,
                        "cluster_size": len(children),
                        "child_doc_freq": _doc_freq(ctx, child_label),
                        "child_score": round(float(getattr(child, "score", 0.0) or 0.0), 4),
                    },
                },
            }
            state.unique_pairs.append(edge)
            state.candidate_logs.append(
                _candidate_log(
                    ctx,
                    parent,
                    child,
                    parent_label,
                    child_label,
                    score,
                    edge["evidence"],
                    method="synthetic_parent_induction",
                )
            )
            existing_edges.add(key)
            connected.add(parent_label)
            connected.add(child_label)
            added_edges += 1
            if len(examples) < 12:
                examples.append({"parent": parent_label, "child": child_label})

    root_stats = _apply_global_root(
        ctx,
        state,
        original_edges=original_edges,
        synthetic_parent_labels=synthetic_parent_labels,
        existing_edges=existing_edges,
    )
    created_parents += int(root_stats["created_parents"])
    added_edges += int(root_stats["added_edges"])

    return {
        "enabled": True,
        "added_edges": added_edges,
        "created_parents": created_parents,
        "clusters": len(ranked_clusters),
        "global_root_edges": root_stats["added_edges"],
        "global_root_created": root_stats["created_parents"] > 0,
        "examples": examples,
    }


def _connected_labels(edges: list[dict]) -> set[str]:
    labels: set[str] = set()
    for edge in edges:
        parent = str(edge.get("hypernym", "") or "")
        child = str(edge.get("hyponym", "") or "")
        if parent and child:
            labels.add(parent)
            labels.add(child)
    return labels


def _classify_orphans(ctx, labels: list[str]) -> dict[str, list[str]]:
    clusters: dict[str, list[str]] = defaultdict(list)
    for label in labels:
        normalized = " ".join(tokenize(label))
        if not normalized or normalized in NOISE_LABELS:
            continue
        if not _passes_child_quality_floor(ctx, label):
            continue
        if is_low_quality_label(label) or concept_quality_flags(label) - {"weak_single_anchor"}:
            continue
        parent = LABEL_TO_PARENT.get(normalized) or _pattern_parent(normalized)
        if parent is None or parent == label:
            continue
        clusters[parent].append(label)
    return dict(clusters)


def _apply_global_root(
    ctx,
    state,
    *,
    original_edges: list[dict],
    synthetic_parent_labels: list[str],
    existing_edges: set[tuple[str, str]],
) -> dict[str, int]:
    if not bool(getattr(ctx.settings, "synthetic_parent_global_root_enabled", True)):
        return {"added_edges": 0, "created_parents": 0}
    root_label = str(
        getattr(ctx.settings, "synthetic_parent_global_root_label", "machine learning concept")
        or "machine learning concept"
    ).strip()
    if not root_label:
        return {"added_edges": 0, "created_parents": 0}

    targets = list(dict.fromkeys(synthetic_parent_labels))
    if bool(getattr(ctx.settings, "synthetic_parent_attach_existing_roots", True)):
        max_existing_roots = max(
            0,
            int(getattr(ctx.settings, "synthetic_parent_max_existing_roots", 8)),
        )
        targets.extend(_rank_existing_roots(ctx, original_edges, root_label)[:max_existing_roots])
    targets = [label for label in dict.fromkeys(targets) if label and label != root_label]
    if len(targets) < 2:
        return {"added_edges": 0, "created_parents": 0}

    root, created = _ensure_parent_concept(ctx, root_label, targets)
    added_edges = 0
    for target_label in targets:
        key = (root_label, target_label)
        if key in existing_edges:
            continue
        target = ctx.concept_map.get(target_label)
        if target is None:
            continue
        score = _root_edge_score(ctx, target_label)
        target_kind = (
            "synthetic_parent"
            if target_label in synthetic_parent_labels
            else "existing_root"
        )
        evidence = {
            "method": "synthetic_global_root",
            "synthetic_global_root": {
                "target_kind": target_kind,
                "root_created": created,
                "target_doc_freq": _doc_freq(ctx, target_label),
                "target_score": round(_score(ctx, target_label), 4),
            },
        }
        state.unique_pairs.append(
            {
                "hypernym": root_label,
                "hyponym": target_label,
                "score": score,
                "evidence": evidence,
            }
        )
        state.candidate_logs.append(
            _candidate_log(
                ctx,
                root,
                target,
                root_label,
                target_label,
                score,
                evidence,
                method="synthetic_global_root",
            )
        )
        existing_edges.add(key)
        added_edges += 1
    return {"added_edges": added_edges, "created_parents": int(created)}


def _rank_existing_roots(ctx, edges: list[dict], global_root_label: str) -> list[str]:
    parents: set[str] = set()
    children: set[str] = set()
    for edge in edges:
        parent = str(edge.get("hypernym", "") or "")
        child = str(edge.get("hyponym", "") or "")
        if parent:
            parents.add(parent)
        if child:
            children.add(child)
    roots = [
        label
        for label in parents - children
        if label
        and label != global_root_label
        and label in getattr(ctx, "concept_map", {})
        and not is_low_quality_label(label)
        and not (concept_quality_flags(label) - {"weak_single_anchor"})
    ]
    return sorted(
        roots,
        key=lambda label: (
            -_doc_freq(ctx, label),
            -_score(ctx, label),
            len(tokenize(label)),
            label,
        ),
    )


def _pattern_parent(label: str) -> str | None:
    tokens = set(tokenize(label))
    if tokens & {"learning", "classification", "clustering", "regression", "prediction", "neural"}:
        return "machine learning method"
    if tokens & {"language", "translation", "text", "token", "transformer", "embedding"}:
        return "natural language processing concept"
    if tokens & {"vision", "image", "video", "segmentation", "detection", "estimation"}:
        return "computer vision concept"
    if tokens & {"robot", "robotic", "robotics", "autonomous", "drone", "manipulation"}:
        return "robotics concept"
    if tokens & {"security", "cryptography", "malware", "phishing", "ransomware", "vulnerability"}:
        return "cybersecurity concept"
    if tokens & {"space", "mars", "moon", "rocket", "satellite", "astronaut", "telescope"}:
        return "space exploration concept"
    if tokens & {"football", "basketball", "tennis", "baseball", "hockey", "sport", "olympic"}:
        return "sports concept"
    if tokens & {"medicine", "health", "vaccine", "surgery", "disease", "diabetes", "cardiology"}:
        return "healthcare concept"
    if tokens & {"finance", "stock", "bond", "banking", "investment", "inflation", "market"}:
        return "finance concept"
    if tokens & {"climate", "energy", "carbon", "renewable", "solar", "wind", "pollution"}:
        return "climate and energy concept"
    if tokens & {"democracy", "election", "law", "rights", "policy", "court", "constitution"}:
        return "politics and law concept"
    if tokens & {"game", "games", "gaming", "esports", "console", "playstation", "xbox"}:
        return "video game concept"
    if "reasoning" in tokens or "problem" in tokens:
        return "reasoning task"
    if "retrieval" in tokens or "retrieved" in tokens:
        return "retrieval method"
    if "benchmark" in tokens or "bench" in tokens:
        return "evaluation benchmark"
    if "safety" in tokens or "harmful" in tokens:
        return "safety topic"
    if "dataset" in tokens or "datasets" in tokens or "embeddings" in tokens:
        return "language resource"
    if "llama" in tokens:
        return "model family"
    return None


def _passes_child_quality_floor(ctx, label: str) -> bool:
    score = _score(ctx, label)
    if score >= float(getattr(ctx.settings, "synthetic_parent_min_child_score", 0.40) or 0.40):
        return True
    docfreq_floor = float(
        getattr(ctx.settings, "synthetic_parent_docfreq_score_floor", 0.32) or 0.32
    )
    min_docfreq = max(
        1,
        int(getattr(ctx.settings, "synthetic_parent_docfreq_min_child_df", 5) or 5),
    )
    return score >= docfreq_floor and _doc_freq(ctx, label) >= min_docfreq


def _ensure_parent_concept(ctx, parent_label: str, children: list[str]) -> tuple[Concept, bool]:
    existing = ctx.concept_map.get(parent_label)
    if existing is not None:
        return existing, False
    avg_score = sum(_score(ctx, child) for child in children) / max(1, len(children))
    concept = Concept(
        id=uuid.uuid4(),
        collection_id=ctx.collection_id,
        canonical=parent_label,
        surface_forms=[parent_label],
        lang=getattr(ctx, "dominant_lang", "en") or "en",
        score=round(max(0.60, min(0.85, avg_score)), 4),
    )
    ctx.session.add(concept)
    ctx.session.flush()
    ctx.concepts.append(concept)
    ctx.concept_map[parent_label] = concept
    ctx.concept_labels.append(parent_label)
    ctx.concept_doc_freq[parent_label] = 0
    ctx.concept_scores[parent_label] = float(concept.score or 0.0)
    if hasattr(ctx, "primary_family_by_concept"):
        ctx.primary_family_by_concept[parent_label] = None
    return concept, True


def _rank_children(ctx, labels: list[str]) -> list[str]:
    return sorted(
        set(labels),
        key=lambda label: (
            -_doc_freq(ctx, label),
            -_score(ctx, label),
            len(tokenize(label)),
            label,
        ),
    )


def _doc_freq(ctx, label: str) -> int:
    return int((getattr(ctx, "concept_doc_freq", {}) or {}).get(label, 0) or 0)


def _score(ctx, label: str) -> float:
    concept = (getattr(ctx, "concept_map", {}) or {}).get(label)
    if concept is not None:
        return float(getattr(concept, "score", 0.0) or 0.0)
    return float((getattr(ctx, "concept_scores", {}) or {}).get(label, 0.0) or 0.0)


def _edge_score(ctx, child_label: str) -> float:
    child_score = _score(ctx, child_label)
    doc_freq_bonus = min(0.08, 0.01 * _doc_freq(ctx, child_label))
    return round(max(0.70, min(0.88, 0.74 + doc_freq_bonus + (0.06 * child_score))), 4)


def _root_edge_score(ctx, target_label: str) -> float:
    target_score = _score(ctx, target_label)
    doc_freq_bonus = min(0.06, 0.008 * _doc_freq(ctx, target_label))
    return round(max(0.74, min(0.90, 0.78 + doc_freq_bonus + (0.05 * target_score))), 4)


def _candidate_log(
    ctx,
    parent: Concept,
    child: Concept,
    parent_label: str,
    child_label: str,
    score: float,
    evidence: dict[str, Any],
    *,
    method: str,
) -> dict[str, Any]:
    return {
        "parent_concept_id": str(parent.id),
        "child_concept_id": str(child.id),
        "parent_label": parent_label,
        "child_label": child_label,
        "lang": getattr(child, "lang", None) or getattr(ctx, "dominant_lang", "en"),
        "method": method,
        "stage": "build",
        "base_score": score,
        "final_score": score,
        "decision": "accepted",
        "risk_score": 0.12,
        "feature_vector": {
            "method": method,
            "synthetic_parent": 1.0,
            "semantic_similarity": score,
            "lexical_similarity": 0.0,
            "cooccurrence_support": 0.0,
        },
        "evidence": evidence,
    }
