from __future__ import annotations

from collections import Counter, defaultdict


def map_clusters_to_labels(true_labels: list[str], predictions: list[str]) -> dict[str, str]:
    if len(true_labels) != len(predictions):
        raise ValueError("true_labels and predictions must have the same length")
    counts: dict[str, Counter[str]] = defaultdict(Counter)
    for true, pred in zip(true_labels, predictions, strict=False):
        counts[pred][true] += 1
    try:
        return _hungarian_mapping(counts)
    except Exception:
        return _majority_mapping(counts)


def apply_label_mapping(predictions: list[str], mapping: dict[str, str]) -> list[str]:
    return [mapping.get(pred, "unmapped") for pred in predictions]


def _majority_mapping(counts: dict[str, Counter[str]]) -> dict[str, str]:
    return {
        cluster: label_counts.most_common(1)[0][0]
        for cluster, label_counts in counts.items()
        if label_counts
    }


def _hungarian_mapping(counts: dict[str, Counter[str]]) -> dict[str, str]:
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    clusters = sorted(counts)
    labels = sorted({label for label_counts in counts.values() for label in label_counts})
    if not clusters or not labels:
        return {}
    matrix = np.zeros((len(clusters), len(labels)), dtype=float)
    for row, cluster in enumerate(clusters):
        for col, label in enumerate(labels):
            matrix[row, col] = -counts[cluster][label]
    rows, cols = linear_sum_assignment(matrix)
    mapping = {clusters[row]: labels[col] for row, col in zip(rows, cols, strict=False)}
    for cluster in clusters:
        if cluster not in mapping and counts[cluster]:
            mapping[cluster] = counts[cluster].most_common(1)[0][0]
    return mapping

