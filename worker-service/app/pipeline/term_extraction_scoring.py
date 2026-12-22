"""
Which candidates become concepts.

A term is worth keeping when it is spread over the collection, when its mentions gather in some
documents instead of being everywhere (residual IDF), and when it is linked to other kept terms:
a class with members in the text is what a taxonomy is made of.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from statistics import median

import numpy as np

from app.pipeline.term_extraction_constants import LIGHT_NOUNS
from app.pipeline.term_extraction_methods import Key, Term, TermIndex

SMALL_COLLECTION = 10  # with fewer documents their chunks are counted instead
LEAST_DISTINCT = 0.01  # orders the terms that no document repeats; a few short texts have no others
FRAGMENT_SHARE = 0.8


def eligible_terms(index: TermIndex, chunk_docs: list[str], min_freq: int, min_doc_freq: int) -> dict[Key, Term]:
    min_doc_freq = min(min_doc_freq, len(set(chunk_docs)))
    kept = {
        key: term
        for key, term in index.terms.items()
        if len(term.mentions) >= min_freq
        and len({chunk_docs[chunk] for chunk, _, _ in term.mentions}) >= min_doc_freq
        and not all(len(word) < 2 or word in LIGHT_NOUNS for word in key)
    }

    def is_fragment(key: Key, term: Term) -> bool:
        """ "reinforcement" is only ever seen in "reinforcement learning"."""
        return any(
            uses >= FRAGMENT_SHARE * len(term.mentions) and index.resolve(longer) in kept and index.resolve(longer) != key
            for longer, uses in term.longer.items()
        )

    return {key: term for key, term in kept.items() if not is_fragment(key, term)}


def residual_idf(units_with_term: int, mentions: int, units: int) -> float:
    """How much more a term clusters than chance would have it. Near zero for "result", high for "robot"."""
    return max(0.0, -math.log2(units_with_term / units) + math.log2(1 - math.exp(-mentions / units)))


def textrank(terms: dict[Key, Term], window: int = 4, rounds: int = 30, damping: float = 0.85) -> dict[Key, float]:
    """PageRank over terms mentioned next to each other; the average is 1."""
    keys = list(terms)
    if not keys:
        return {}
    places = sorted((chunk, start, n) for n, key in enumerate(keys) for chunk, start, _ in terms[key].mentions)
    links: Counter = Counter()
    for i, (chunk, _, a) in enumerate(places):
        for other_chunk, _, b in places[i + 1 : i + 1 + window]:
            if other_chunk == chunk and a != b:
                links[a, b] += 1
                links[b, a] += 1
    score = np.ones(len(keys))
    if links:
        source, target = np.array(list(links)).T
        weight = np.fromiter(links.values(), float)
        weight /= np.bincount(source, weight, len(keys))[source]
        for _ in range(rounds):
            score = 1 - damping + damping * np.bincount(target, weight * score[source], len(keys))
    return dict(zip(keys, score.tolist()))


def score_terms(
    terms: dict[Key, Term],
    links: Iterable[tuple[Key, Key]],
    chunk_docs: list[str],
    method: str,
    limit: int,
) -> dict[Key, float]:
    """The best `limit` terms, scores in 0..1 where 0.5 is a typical candidate. `links` are (class, member) pairs.

    `method` says what makes a term prominent: "tfidf" its spread over the documents, "textrank" its
    place in the graph of neighbouring terms, "both" the mean of the two.
    """
    if not terms:
        return {}
    docs = len(set(chunk_docs))
    children, parents = defaultdict(set), defaultdict(set)
    for parent, child in links:
        children[parent].add(child)
        parents[child].add(parent)

    spread: dict[Key, float] = {}
    distinct: dict[Key, float] = {}
    for key, term in terms.items():
        per_doc = Counter(chunk_docs[chunk] for chunk, _, _ in term.mentions)
        spread[key] = sum(math.log1p(count) for count in per_doc.values())
        if docs >= SMALL_COLLECTION:
            ridf = residual_idf(len(per_doc), len(term.mentions), docs)
        else:
            ridf = residual_idf(len({chunk for chunk, _, _ in term.mentions}), len(term.mentions), len(chunk_docs))
        distinct[key] = max(LEAST_DISTINCT, min(1.0, ridf / 1.5))
    mean = sum(spread.values()) / len(spread)
    weight = {key: value / mean for key, value in spread.items()}
    if method != "tfidf":
        central = textrank(terms)
        weight = central if method == "textrank" else {key: (weight[key] + central[key]) / 2 for key in terms}
    weight = {key: value * math.log2(1 + len(key)) for key, value in weight.items()}

    # Links count only between terms that are kept themselves, so the choice is repeated until it settles.
    # Terms of the previous round count too: otherwise a class and its member can push each other out in turns.
    scores = {key: weight[key] * distinct[key] for key in terms}
    chosen: set[Key] = set()
    for _ in range(8):
        best = set(sorted(terms, key=lambda key: (-scores[key], key))[:limit])
        if best == chosen:
            break
        near, chosen = best | chosen, best
        scores = {
            key: weight[key]
            * (distinct[key] + min(1.0, len(children[key] & near) / 3) + 0.3 * bool(parents[key] & near))
            for key in terms
        }
    typical = median(scores.values())
    ranked = sorted(chosen, key=lambda key: (-scores[key], key))
    return {key: scores[key] / (scores[key] + typical) if scores[key] else 0.0 for key in ranked}
