from __future__ import annotations

from typing import Any

import numpy as np

from app.config import config
from app.logger import get_logger

log = get_logger(__name__)

_MODEL_CACHE: dict[tuple[str, str, Any], Any] = {}


def clear_embedding_model_cache() -> None:
    _MODEL_CACHE.clear()


def _load_sentence_transformer(model_name: str) -> Any:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise ImportError("sentence-transformers not available") from exc

    cache_key = ("sentence_transformers", model_name, SentenceTransformer)
    model = _MODEL_CACHE.get(cache_key)
    if model is None:
        log.info("Loading embedding model: backend=sentence_transformers model=%s", model_name)
        model = SentenceTransformer(model_name)
        _MODEL_CACHE[cache_key] = model
    return model


def encode_texts(texts: list[str], *, normalize: bool = True) -> np.ndarray:
    if not texts:
        return np.empty((0, 0), dtype=float)

    backend = (config.embedding_backend or "sentence_transformers").strip().lower()
    if backend != "sentence_transformers":
        raise ValueError(f"Unsupported embedding backend: {config.embedding_backend}")

    model_name = config.embedding_model_name or "paraphrase-multilingual-MiniLM-L12-v2"
    model = _load_sentence_transformer(model_name)
    try:
        vectors = model.encode(
            texts,
            show_progress_bar=False,
            normalize_embeddings=bool(normalize),
            batch_size=max(1, int(config.embedding_batch_size)),
        )
    except TypeError:
        vectors = model.encode(
            texts,
            show_progress_bar=False,
            normalize_embeddings=bool(normalize),
        )
    return np.asarray(vectors, dtype=float)
