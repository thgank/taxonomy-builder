"""
Evaluation stage: numbers that describe a built taxonomy, stored in taxonomy_versions.quality_metrics.

They tell how much of the collection is in the tree, what shape it has, how sure the method was and what
reviewers said. They do not tell whether the edges are right: for that, people have to label a sample.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from statistics import fmean, stdev
from typing import Any

from sqlalchemy.orm import Session

from app.config import config
from app.db import Concept, ConceptOccurrence, DocumentChunk, TaxonomyEdge, TaxonomyVersion
from app.job_helper import add_job_event, is_job_cancelled, update_job_status, update_taxonomy_status
from app.logger import get_logger
from app.pipeline.taxonomy_quality import compute_graph_quality
from app.pipeline.taxonomy_text import is_low_quality_label, tokenize

log = get_logger(__name__)

LOW_SCORE = 0.77  # edges to check first: the sense of the term is a guess, or one weak pattern states the relation
MAX_EXAMPLES = 12
_BUCKETS = ((0.3, "0.0-0.3"), (0.5, "0.3-0.5"), (0.7, "0.5-0.7"), (0.9, "0.7-0.9"), (2.0, "0.9-1.0"))


def _evidence(edge: TaxonomyEdge) -> list[dict[str, Any]]:
    evidence = [edge.evidence] if isinstance(edge.evidence, dict) else edge.evidence or []
    return [item for item in evidence if isinstance(item, dict)]


def _ends(edge: TaxonomyEdge) -> tuple[str, str]:
    return str(edge.parent_concept_id), str(edge.child_concept_id)


def _compute_structural_metrics(
    terms: list[Concept], edges: list[TaxonomyEdge], candidate_ids: set[str] | None = None
) -> dict[str, Any]:
    if not terms:
        return {"error": "no_concepts"}
    children: dict[str, list[str]] = defaultdict(list)
    for parent, child in map(_ends, edges):
        children[parent].append(child)
    below = {child for found in children.values() for child in found}
    in_tree = below | set(children)
    roots = set(children) - below

    depths = dict.fromkeys(roots, 0)
    queue = list(roots)
    for node in queue:  # grows while it is read
        for child in children.get(node, ()):
            if child not in depths:
                depths[child] = depths[node] + 1
                queue.append(child)

    def coverage(ids: set[str]) -> float:
        return round(len(in_tree & ids) / len(ids), 4) if ids else 0.0

    ids = {str(c.id) for c in terms}
    good = {str(c.id) for c in terms if not is_low_quality_label(c.canonical)}
    candidates = good if candidate_ids is None else candidate_ids
    by_language = {}
    for lang in sorted({c.lang or "unknown" for c in terms}):
        of_lang = {str(c.id) for c in terms if (c.lang or "unknown") == lang}
        by_language[lang] = {
            "concepts": len(of_lang),
            "connected": len(of_lang & in_tree),
            "coverage": coverage(of_lang),
            "min_coverage_target": round(config.per_lang_min_coverage, 4),
            "meets_min_coverage": coverage(of_lang) >= config.per_lang_min_coverage,
        }
    return {
        "total_concepts": len(ids),
        "added_classes": len(in_tree - ids),
        "high_quality_concepts": len(good),
        "candidate_concepts": len(candidates),
        "total_edges": len(edges),
        "root_count": len(roots),
        "leaf_count": len(below - set(children)),
        "orphan_count": len(ids - in_tree),
        "max_depth": max(depths.values(), default=0),
        "avg_depth": round(fmean(depths.values()), 2) if depths else 0.0,
        "avg_branching_factor": round(fmean(map(len, children.values())), 2) if children else 0.0,
        "max_branching_factor": max(map(len, children.values()), default=0),
        "coverage": coverage(ids),
        "coverage_high_quality": coverage(good),
        "coverage_candidate_set": coverage(candidates),
        "by_language": by_language,
    }


def _compute_edge_confidence_stats(edges: list[TaxonomyEdge]) -> dict[str, Any]:
    scores = [e.score for e in edges if e.score is not None]
    if not scores:
        return {"count": len(edges), "scored": 0}
    distribution = {name: 0 for _, name in _BUCKETS}
    for score in scores:
        distribution[next(name for limit, name in _BUCKETS if score < limit)] += 1
    return {
        "count": len(edges),
        "scored": len(scores),
        "avg_score": round(fmean(scores), 4),
        "min_score": round(min(scores), 4),
        "max_score": round(max(scores), 4),
        "std_dev": round(stdev(scores), 4) if len(scores) > 1 else 0.0,
        "score_distribution": distribution,
        "method_distribution": dict(Counter(item.get("method", "unknown") for e in edges for item in _evidence(e))),
    }


def _compute_graph_connectivity_metrics(
    concepts: list[Concept], edges: list[TaxonomyEdge], candidate_ids: set[str]
) -> dict[str, Any]:
    """`concepts` are the terms and the classes of the tree."""
    label = {str(c.id): c.canonical for c in concepts}
    pairs = [
        (parent, child, {"hypernym": label[parent], "hyponym": label[child], "evidence": _evidence(edge)})
        for edge in edges
        for parent, child in [_ends(edge)]
        if parent in label and child in label
    ]

    def report(ids: set[str]) -> dict[str, Any]:
        inside = [pair for parent, child, pair in pairs if parent in ids and child in ids]
        return {"denominator": len(ids), "edge_count": len(inside), **compute_graph_quality(inside, len(ids))}

    by_language = {}
    for lang in sorted({c.lang or "unknown" for c in concepts}):
        ids = {str(c.id) for c in concepts if (c.lang or "unknown") == lang}
        by_language[lang] = {"all_concepts": report(ids), "candidate_concepts": report(ids & candidate_ids)}
    return {
        "all_concepts": report(set(label)),
        "candidate_concepts": report(candidate_ids & set(label)),
        "by_language": by_language,
    }


def _compute_risk_metrics(
    concepts: list[Concept], edges: list[TaxonomyEdge], graph: dict[str, Any]
) -> dict[str, Any]:
    label = {str(c.id): c.canonical for c in concepts}
    low_score = sum(1 for e in edges if (e.score or 0.0) <= LOW_SCORE)
    categories = {_ends(e)[1] for e in edges if any(item.get("method") == "category" for item in _evidence(e))}
    reversed_edges = []  # "language model" above "model": the child names the wider class
    for edge in edges:
        parent, child = (label.get(node, "") for node in _ends(edge))
        if _ends(edge)[0] not in categories and set(tokenize(child)) < set(tokenize(parent)):
            reversed_edges.append({"parent": parent, "child": child, "score": round(edge.score or 0.0, 4)})
    alone = graph["disconnected_concept_count"]
    components = graph["connected_component_count"] + alone
    return {
        "component_count": components,
        "largest_component_size": graph["largest_component_size"],
        "isolated_components_count": alone,
        "nontrivial_component_count": graph["nontrivial_component_count"],
        "isolated_component_ratio": round(alone / max(1, len(concepts)), 4),
        "fragmentation_index": round(components / max(1, len(concepts)), 4),
        "low_score_threshold": LOW_SCORE,
        "low_score_edge_count": low_score,
        "low_score_edge_ratio": round(low_score / max(1, len(edges)), 4),
        "orientation_risk_count": len(reversed_edges),
        "orientation_risk_ratio": round(len(reversed_edges) / max(1, len(edges)), 4),
        "orientation_risk_examples": reversed_edges[:MAX_EXAMPLES],
    }


def _compute_manual_review_metrics(edges: list[TaxonomyEdge]) -> dict[str, Any]:
    verdicts = [bool(e.approved) for e in edges if e.approved is not None]
    approved = sum(verdicts)
    rejected = len(verdicts) - approved
    return {
        "reviewed_edges": len(verdicts),
        "approved_edges": approved,
        "rejected_edges": rejected,
        "manual_disagreement_rate": round(rejected / max(1, len(verdicts)), 4),
        "manual_approval_rate": round(approved / max(1, len(verdicts)), 4),
    }


def _compute_cross_lang_consistency(concepts: list[Concept], edges: list[TaxonomyEdge]) -> dict[str, Any]:
    """Do two languages that share a pair of names agree which of them is the class?"""
    by_id = {str(c.id): c for c in concepts}
    langs: dict[tuple[str, str], set[str]] = defaultdict(set)
    for edge in edges:
        parent, child = (by_id.get(node) for node in _ends(edge))
        if parent and child:
            pair = " ".join(tokenize(parent.canonical)[:4]), " ".join(tokenize(child.canonical)[:4])
            if all(pair) and pair[0] != pair[1]:
                langs[pair].add((parent.lang or child.lang or "unknown").lower()[:2])
    comparable = consistent = 0
    conflicts = []
    for (parent, child), forward in langs.items():
        reverse = langs.get((child, parent), set())
        if len(forward | reverse) < 2:
            continue
        comparable += 1
        if not reverse:
            consistent += 1
        else:
            conflicts.append(
                {
                    "pair": {"parent_anchor": parent, "child_anchor": child},
                    "langs_forward": sorted(forward),
                    "langs_reverse": sorted(reverse),
                }
            )
    share = consistent / comparable if comparable else 1.0
    return {
        "comparable_pairs": comparable,
        "consistent_pairs": consistent,
        "cross_lang_consistency": round(share, 4),
        "cross_lang_consistency_target": round(config.cross_lang_consistency_min, 4),
        "meets_target": share >= config.cross_lang_consistency_min,
        "sample_conflicts": conflicts[:MAX_EXAMPLES],
    }


def _compute_precision_proxy_metrics(concepts: list[Concept], edges: list[TaxonomyEdge]) -> dict[str, Any]:
    """Edges of the tree that the language model doubts, and edges between names that say little."""
    label = {str(c.id): c.canonical for c in concepts}
    found: dict[str, list[dict[str, Any]]] = {"llm_accept_selected": [], "llm_reject_selected": [], "generic_label_edges": []}
    for edge in edges:
        parent, child = (label.get(node, "") for node in _ends(edge))
        shown = {"parent": parent, "child": child, "score": round(edge.score or 0.0, 4)}
        verdicts = [item["llm"] for item in _evidence(edge) if isinstance(item.get("llm"), dict)]
        # A node with a rejected parent has another one now, the verdict is not about this edge.
        decisions = {verdict.get("decision") for verdict in verdicts if not verdict.get("rejected_parent")}
        for decision in decisions & {"accept", "reject"}:
            found[f"llm_{decision}_selected"].append(shown)
        if is_low_quality_label(parent) or is_low_quality_label(child):
            found["generic_label_edges"].append(shown)

    def share(name: str) -> float:
        return round(len(found[name]) / max(1, len(edges)), 4)

    return {
        "total_edges": len(edges),
        "llm_reject_selected_count": len(found["llm_reject_selected"]),
        "llm_reject_selected_ratio": share("llm_reject_selected"),
        "llm_accept_selected_count": len(found["llm_accept_selected"]),
        "llm_accept_selected_ratio": share("llm_accept_selected"),
        "generic_label_edge_count": len(found["generic_label_edges"]),
        "generic_label_edge_ratio": share("generic_label_edges"),
        "examples": {name: found[name][:MAX_EXAMPLES] for name in ("llm_reject_selected", "generic_label_edges")},
    }


def _compute_quality_score_10(
    structural: dict[str, Any],
    graph: dict[str, Any],
    risk: dict[str, Any],
    manual_review: dict[str, Any],
    precision_proxy: dict[str, Any],
) -> float:
    """One number for the shape of the tree. Do not rank methods with it: a tree of wrong edges can score high."""
    # A clean tree is not broken only because some terms found no place in it.
    connected = 0.65 * graph["largest_component_ratio"] + 0.35 * graph["connected_largest_component_ratio"]
    score = (
        0.30 * structural.get("coverage_candidate_set", 0.0)
        + 0.25 * connected
        + 0.15 * (1.0 - risk["fragmentation_index"])
        + 0.10 * (1.0 - risk["low_score_edge_ratio"])
        + 0.10 * (1.0 - min(1.0, graph["hubness"] / config.quality_max_hubness))
        + 0.10 * (1.0 - manual_review["manual_disagreement_rate"])
        - 0.22 * precision_proxy["llm_reject_selected_ratio"]
        - 0.14 * precision_proxy["generic_label_edge_ratio"]
        + 0.04 * precision_proxy["llm_accept_selected_ratio"]
    )
    return round(max(0.0, min(10.0, 10.0 * score)), 3)


def _load(session: Session, collection_id: str, taxonomy_version_id: str):
    """The terms, the nodes (terms and classes of this tree), the edges, and the documents of every concept."""
    concepts = session.query(Concept).filter(Concept.collection_id == collection_id).all()
    edges = session.query(TaxonomyEdge).filter(TaxonomyEdge.taxonomy_version_id == taxonomy_version_id).all()
    rows = (
        session.query(ConceptOccurrence.concept_id, DocumentChunk.document_id)
        .join(DocumentChunk, ConceptOccurrence.chunk_id == DocumentChunk.id)
        .filter(ConceptOccurrence.concept_id.in_([c.id for c in concepts]))
        .all()
    )
    documents: dict[str, set[str]] = defaultdict(set)
    for concept_id, document_id in rows:
        documents[str(concept_id)].add(str(document_id))
    in_tree = {node for edge in edges for node in _ends(edge)}
    terms = [c for c in concepts if str(c.id) in documents]  # the texts do not mention the classes that a build adds
    nodes = [c for c in concepts if str(c.id) in documents or str(c.id) in in_tree]
    return terms, nodes, edges, documents


def handle_evaluate(session: Session, msg: dict) -> None:
    job_id = str(msg.get("jobId") or msg.get("job_id"))
    collection_id = str(msg.get("collectionId") or msg.get("collection_id"))
    taxonomy_version_id = str(msg.get("taxonomyVersionId") or msg.get("taxonomy_version_id"))

    def report(message: str, progress: int) -> None:
        add_job_event(session, job_id, "INFO", message)
        update_job_status(session, job_id, "RUNNING", progress=progress)

    report("Evaluation started", 0)
    terms, nodes, edges, documents = _load(session, collection_id, taxonomy_version_id)
    if is_job_cancelled(session, job_id):
        return

    candidates = {str(c.id) for c in terms if len(documents[str(c.id)]) >= 2 and not is_low_quality_label(c.canonical)}
    classes = {str(c.id) for c in nodes} - {str(c.id) for c in terms}
    structural = _compute_structural_metrics(terms, edges, candidates)
    report(f"Structural metrics: {structural.get('total_edges', 0)} edges, depth={structural.get('max_depth', 0)}, {_shares(structural)}", 50)
    edge_stats = _compute_edge_confidence_stats(edges)
    report(f"Edge confidence: avg={edge_stats.get('avg_score', 0):.3f}, std={edge_stats.get('std_dev', 0):.3f}", 75)

    connectivity = _compute_graph_connectivity_metrics(nodes, edges, candidates | classes)
    graph = connectivity["all_concepts"]
    risk = _compute_risk_metrics(nodes, edges, graph)
    review = _compute_manual_review_metrics(edges)
    consistency = _compute_cross_lang_consistency(nodes, edges)
    precision_proxy = _compute_precision_proxy_metrics(nodes, edges)
    score = _compute_quality_score_10(structural, graph, risk, review, precision_proxy) if edges else 0.0
    for name in (
        "largest_component_ratio", "largest_component_size", "connected_concept_count", "disconnected_concept_count",
        "connected_largest_component_ratio", "disconnected_concept_ratio", "hubness", "lexical_noise_rate",
    ):  # fmt: skip
        structural[name] = graph[name]
    for name in ("component_count", "nontrivial_component_count", "isolated_components_count", "fragmentation_index"):
        structural[name] = risk[name]
    report(
        f"Fragmentation/risk: components={risk['component_count']}, "
        f"fragmentation_index={risk['fragmentation_index']:.3f}, "
        f"low_score_edges={risk['low_score_edge_count']}, "
        f"orientation_risk={risk['orientation_risk_count']}, "
        f"manual_disagreement={review['manual_disagreement_rate']:.3f}, "
        f"cross_lang_consistency={consistency['cross_lang_consistency']:.3f}, "
        f"llm_reject_selected={precision_proxy['llm_reject_selected_count']}, "
        f"generic_label_edges={precision_proxy['generic_label_edge_count']}",
        90,
    )

    version = session.query(TaxonomyVersion).filter(TaxonomyVersion.id == taxonomy_version_id).first()
    if version:
        version.quality_metrics = {
            "schema_version": 3,
            "structural": structural,
            "graph_connectivity": connectivity,
            "edge_confidence": edge_stats,
            "risk": risk,
            "precision_proxy": precision_proxy,
            "manual_review": review,
            "cross_lang_consistency": consistency,
            "quality_score_10": score,
        }
        update_taxonomy_status(session, taxonomy_version_id, "READY")
    report(
        f"Evaluation complete: {_shares(structural)}, edges={structural.get('total_edges', 0)}, "
        f"avg_confidence={edge_stats.get('avg_score', 0):.3f}, quality_score_10={score:.2f}",
        100,
    )
    log.info("Evaluation complete for taxonomy %s: %d terms, %d edges", taxonomy_version_id, len(terms), len(edges))


def _shares(structural: dict[str, Any]) -> str:
    return ", ".join(
        f"{short}={structural.get(name, 0):.1%}"
        for short, name in (
            ("coverage", "coverage"),
            ("coverage_hq", "coverage_high_quality"),
            ("coverage_candidate", "coverage_candidate_set"),
        )
    )
