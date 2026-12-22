from __future__ import annotations

from research.evaluation.label_mapping import apply_label_mapping, map_clusters_to_labels


def classification_metrics(true_labels: list[str], predictions: list[str]) -> dict[str, float | int]:
    from sklearn.metrics import accuracy_score, precision_recall_fscore_support

    mapping = map_clusters_to_labels(true_labels, predictions)
    mapped = apply_label_mapping(predictions, mapping)
    precision_macro, recall_macro, f1_macro, _ = precision_recall_fscore_support(
        true_labels,
        mapped,
        average="macro",
        zero_division=0,
    )
    precision_weighted, recall_weighted, f1_weighted, _ = precision_recall_fscore_support(
        true_labels,
        mapped,
        average="weighted",
        zero_division=0,
    )
    return {
        "accuracy": float(accuracy_score(true_labels, mapped)),
        "precision_macro": float(precision_macro),
        "recall_macro": float(recall_macro),
        "f1_macro": float(f1_macro),
        "precision_weighted": float(precision_weighted),
        "recall_weighted": float(recall_weighted),
        "f1_weighted": float(f1_weighted),
        "num_clusters": len(set(predictions)),
        "num_labels": len(set(true_labels)),
    }


def confusion_matrix_data(true_labels: list[str], predictions: list[str]) -> tuple[list[str], list[list[int]]]:
    from sklearn.metrics import confusion_matrix

    mapping = map_clusters_to_labels(true_labels, predictions)
    mapped = apply_label_mapping(predictions, mapping)
    labels = sorted(set(true_labels) | set(mapped))
    matrix = confusion_matrix(true_labels, mapped, labels=labels)
    return labels, matrix.astype(int).tolist()

