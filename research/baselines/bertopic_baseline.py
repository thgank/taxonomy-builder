from __future__ import annotations

from collections import Counter, defaultdict

import numpy as np

from research.baselines.common import MethodResult, topic_frequencies
from research.datasets.schema import ResearchDocument
from research.preprocessing.clean_text import corpus_texts, labels, tokenize_words


def run_bertopic_or_fallback(
    docs: list[ResearchDocument],
    embeddings: np.ndarray,
    *,
    n_topics: int,
    top_n_words: int = 10,
) -> MethodResult:
    try:
        return _run_bertopic(docs, embeddings, top_n_words=top_n_words)
    except Exception as exc:
        result = _run_embedding_kmeans_fallback(
            docs,
            embeddings,
            n_topics=n_topics,
            top_n_words=top_n_words,
        )
        result.artifacts["fallback_reason"] = f"{type(exc).__name__}: {exc}"
        return result


def _run_bertopic(
    docs: list[ResearchDocument],
    embeddings: np.ndarray,
    *,
    top_n_words: int,
) -> MethodResult:
    from bertopic import BERTopic  # type: ignore

    texts = corpus_texts(docs)
    model = BERTopic(verbose=False)
    topics_raw, _probs = model.fit_transform(texts, embeddings)
    predictions = [f"topic_{int(topic)}" for topic in topics_raw]
    topics = {
        f"topic_{topic_id}": [word for word, _score in model.get_topic(topic_id)[:top_n_words]]
        for topic_id in set(topics_raw)
        if topic_id != -1 and model.get_topic(topic_id)
    }
    return MethodResult(
        method="bertopic",
        document_ids=[doc.doc_id for doc in docs],
        predictions=predictions,
        labels=labels(docs),
        topics=topics,
        topic_frequencies=topic_frequencies(predictions),
        artifacts={
            "topic_embeddings": getattr(model, "topic_embeddings_", np.empty((0, 0))).tolist()
            if getattr(model, "topic_embeddings_", None) is not None
            else [],
        },
    )


def _run_embedding_kmeans_fallback(
    docs: list[ResearchDocument],
    embeddings: np.ndarray,
    *,
    n_topics: int,
    top_n_words: int,
) -> MethodResult:
    from sklearn.cluster import KMeans

    model = KMeans(n_clusters=n_topics, n_init="auto", random_state=42)
    raw_predictions = model.fit_predict(embeddings)
    predictions = [f"topic_{int(value)}" for value in raw_predictions]
    grouped: dict[str, Counter[str]] = defaultdict(Counter)
    for doc, pred in zip(docs, predictions, strict=False):
        grouped[pred].update(tokenize_words(doc.text))
    topics = {
        topic: [word for word, _count in counts.most_common(top_n_words)]
        for topic, counts in grouped.items()
    }
    return MethodResult(
        method="bertopic_fallback",
        document_ids=[doc.doc_id for doc in docs],
        predictions=predictions,
        labels=labels(docs),
        topics=topics,
        topic_frequencies=topic_frequencies(predictions),
        artifacts={"n_topics": n_topics, "topic_embeddings": model.cluster_centers_.round(6).tolist()},
    )
