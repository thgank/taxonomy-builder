from __future__ import annotations

from pathlib import Path

import numpy as np

from research.baselines.common import MethodResult, topic_frequencies
from research.datasets.schema import ResearchDocument
from research.preprocessing.clean_text import labels


def run_agglomerative(
    docs: list[ResearchDocument],
    embeddings: np.ndarray,
    *,
    n_clusters: int,
    linkage: str = "ward",
) -> MethodResult:
    from sklearn.cluster import AgglomerativeClustering

    model = AgglomerativeClustering(n_clusters=n_clusters, linkage=linkage)
    raw_predictions = model.fit_predict(embeddings)
    predictions = [f"cluster_{int(value)}" for value in raw_predictions]
    return MethodResult(
        method="agglomerative",
        document_ids=[doc.doc_id for doc in docs],
        predictions=predictions,
        labels=labels(docs),
        topics={},
        topic_frequencies=topic_frequencies(predictions),
        artifacts={"n_clusters": n_clusters, "linkage": linkage},
    )


def save_linkage_matrix(embeddings: np.ndarray, output_path: str | Path, *, method: str = "ward") -> None:
    from scipy.cluster.hierarchy import linkage

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    matrix = linkage(embeddings, method=method)
    np.save(output_path, matrix)

