from __future__ import annotations

import numpy as np


def clustering_metrics(
    embeddings: np.ndarray,
    true_labels: list[str],
    predictions: list[str],
) -> dict[str, float | None]:
    from sklearn.metrics import (
        adjusted_rand_score,
        calinski_harabasz_score,
        davies_bouldin_score,
        normalized_mutual_info_score,
        silhouette_score,
    )

    encoded = _encode(predictions)
    out: dict[str, float | None] = {
        "adjusted_rand": float(adjusted_rand_score(true_labels, predictions)),
        "normalized_mutual_info": float(normalized_mutual_info_score(true_labels, predictions)),
        "silhouette": None,
        "davies_bouldin": None,
        "calinski_harabasz": None,
    }
    if len(set(encoded)) > 1 and len(set(encoded)) < len(encoded):
        out["silhouette"] = float(silhouette_score(embeddings, encoded))
        out["davies_bouldin"] = float(davies_bouldin_score(embeddings, encoded))
        out["calinski_harabasz"] = float(calinski_harabasz_score(embeddings, encoded))
    return out


def _encode(values: list[str]) -> list[int]:
    mapping = {value: idx for idx, value in enumerate(sorted(set(values)))}
    return [mapping[value] for value in values]

