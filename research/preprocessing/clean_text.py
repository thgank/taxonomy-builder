from __future__ import annotations

import re
from collections import Counter
from typing import Iterable

from research.datasets.schema import ResearchDocument


_NON_WORD = re.compile(r"[^a-zA-Z0-9\s\-]+")
_SPACES = re.compile(r"\s+")
_STOPWORDS = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "by",
    "for",
    "from",
    "in",
    "is",
    "it",
    "of",
    "on",
    "or",
    "that",
    "the",
    "this",
    "to",
    "with",
}


def clean_text(text: str, *, lowercase: bool = True, remove_stopwords: bool = False) -> str:
    text = text.lower() if lowercase else text
    text = _NON_WORD.sub(" ", text)
    text = _SPACES.sub(" ", text).strip()
    if remove_stopwords:
        text = " ".join(token for token in text.split() if token not in _STOPWORDS)
    return text


def tokenize_words(text: str, *, remove_stopwords: bool = True) -> list[str]:
    cleaned = clean_text(text, lowercase=True, remove_stopwords=remove_stopwords)
    return [token for token in cleaned.split() if len(token) > 1 and not token.isdigit()]


def corpus_texts(docs: Iterable[ResearchDocument], *, clean: bool = True) -> list[str]:
    return [clean_text(doc.text) if clean else doc.text for doc in docs]


def labels(docs: Iterable[ResearchDocument]) -> list[str]:
    return [doc.label or "unknown" for doc in docs]


def document_lengths(docs: Iterable[ResearchDocument]) -> list[int]:
    return [len(tokenize_words(doc.text, remove_stopwords=False)) for doc in docs]


def top_words(docs: Iterable[ResearchDocument], *, top_n: int = 20) -> list[tuple[str, int]]:
    counts: Counter[str] = Counter()
    for doc in docs:
        counts.update(tokenize_words(doc.text))
    return counts.most_common(top_n)

