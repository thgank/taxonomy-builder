from __future__ import annotations

import warnings

from research.baselines.common import MethodResult, topic_frequencies
from research.datasets.schema import ResearchDocument
from research.preprocessing.clean_text import corpus_texts, labels


def run_lda(
    docs: list[ResearchDocument],
    *,
    n_topics: int,
    max_features: int = 5000,
    random_state: int = 42,
    top_n_words: int = 10,
) -> MethodResult:
    from sklearn.decomposition import LatentDirichletAllocation
    from sklearn.feature_extraction.text import CountVectorizer

    texts = corpus_texts(docs)
    vectorizer = CountVectorizer(max_features=max_features, stop_words="english")
    matrix = vectorizer.fit_transform(texts)
    model = LatentDirichletAllocation(
        n_components=n_topics,
        random_state=random_state,
        learning_method="batch",
    )
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=RuntimeWarning, module="sklearn")
        topic_matrix = model.fit_transform(matrix)
    predictions = [f"topic_{int(idx)}" for idx in topic_matrix.argmax(axis=1)]
    feature_names = vectorizer.get_feature_names_out()
    topics = {
        f"topic_{topic_idx}": [
            str(feature_names[i])
            for i in component.argsort()[-top_n_words:][::-1]
        ]
        for topic_idx, component in enumerate(model.components_)
    }
    return MethodResult(
        method="lda",
        document_ids=[doc.doc_id for doc in docs],
        predictions=predictions,
        labels=labels(docs),
        topics=topics,
        topic_frequencies=topic_frequencies(predictions),
        artifacts={
            "n_topics": n_topics,
            "max_features": max_features,
            "document_topic_matrix": topic_matrix.round(6).tolist(),
        },
    )
