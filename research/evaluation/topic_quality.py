from __future__ import annotations

from itertools import combinations

from research.preprocessing.clean_text import tokenize_words


def topic_diversity(topics: dict[str, list[str]], *, top_k: int = 10) -> float:
    words = [word for topic_words in topics.values() for word in topic_words[:top_k]]
    if not words:
        return 0.0
    return len(set(words)) / len(words)


def simple_topic_coherence(texts: list[str], topics: dict[str, list[str]], *, top_k: int = 10) -> float:
    doc_tokens = [set(tokenize_words(text)) for text in texts]
    scores: list[float] = []
    for words in topics.values():
        selected = [word for word in words[:top_k] if word]
        pairs = list(combinations(selected, 2))
        if not pairs:
            continue
        pair_scores: list[float] = []
        for left, right in pairs:
            left_docs = sum(1 for tokens in doc_tokens if left in tokens)
            both_docs = sum(1 for tokens in doc_tokens if left in tokens and right in tokens)
            pair_scores.append(both_docs / max(1, left_docs))
        scores.append(sum(pair_scores) / len(pair_scores))
    return float(sum(scores) / len(scores)) if scores else 0.0


def topic_quality_metrics(texts: list[str], topics: dict[str, list[str]]) -> dict[str, float | int]:
    return {
        "topic_count": len(topics),
        "topic_diversity": topic_diversity(topics),
        "simple_coherence": simple_topic_coherence(texts, topics),
    }

