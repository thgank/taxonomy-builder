from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np


@dataclass(frozen=True)
class FeatureBundle:
    matrix: np.ndarray
    labels: list[str]
    vectorizer_vocabulary: dict[str, int] | None = None


def build_tfidf_matrix(texts: list[str], *, max_features: int = 5000):
    from sklearn.feature_extraction.text import TfidfVectorizer

    vectorizer = TfidfVectorizer(max_features=max_features, stop_words="english")
    matrix = vectorizer.fit_transform(texts)
    return matrix, vectorizer


def build_embeddings(
    texts: list[str],
    *,
    backend: str = "tfidf_svd",
    dim: int = 64,
    max_features: int = 5000,
    cache_path: str | Path | None = None,
) -> np.ndarray:
    if cache_path:
        path = Path(cache_path)
        if path.exists():
            return np.load(path)
    if backend == "sentence_transformers":
        matrix = _sentence_transformer_embeddings(texts)
    else:
        matrix = _tfidf_svd_embeddings(texts, dim=dim, max_features=max_features)
    if cache_path:
        path = Path(cache_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        np.save(path, matrix)
    return matrix


def _tfidf_svd_embeddings(texts: list[str], *, dim: int, max_features: int) -> np.ndarray:
    from sklearn.decomposition import TruncatedSVD
    from sklearn.preprocessing import normalize

    tfidf, _vectorizer = build_tfidf_matrix(texts, max_features=max_features)
    if tfidf.shape[0] <= 12:
        return normalize(tfidf.toarray()).astype("float32")
    max_components = max(1, min(dim, tfidf.shape[0] - 1, tfidf.shape[1] - 1))
    if max_components <= 1:
        return normalize(tfidf.toarray()).astype("float32")
    svd = TruncatedSVD(n_components=max_components, random_state=42)
    dense = svd.fit_transform(tfidf)
    return normalize(dense).astype("float32")


def _sentence_transformer_embeddings(texts: list[str]) -> np.ndarray:
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    return np.asarray(model.encode(texts, normalize_embeddings=True), dtype="float32")
