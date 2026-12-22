"""
Which sense of the lexicon a term has in these texts.

A sense fits if its definition is close to the sentences around the term, if it is a usual sense of the word,
and if it is related to the senses of the terms that appear in the same chunks.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from itertools import combinations

import numpy as np

from app.pipeline.lexicon import Lexicon

MAX_SENSES = 16
NEIGHBOURS = 12
# Tuned on 2,200 senses of the terms of eight collections checked by hand; the quality hardly changes nearby.
COMMON_FIT = 0.7  # share of the similarity to all texts that is taken off: some definitions fit everything
SPREAD = 0.07  # standard deviation that the similarities of the senses of a term are brought to
USUAL = 0.12  # weight of the logarithm of the frequency of a sense
COHERENCE = 0.45
TEMPERATURE = 0.07
_ROUNDS = 4

Senses = dict[int, float]  # sense -> probability, the most likely first


def choose_senses(
    candidates: Mapping[str, Mapping[int, float]],
    contexts: Mapping[str, Sequence[str]],
    neighbours: Mapping[str, Sequence[tuple[str, float]]],
    lexicon: Lexicon,
    lang_of: Mapping[str, str],
    encode: Callable[[list[str]], np.ndarray],
) -> dict[str, Senses]:
    """`candidates`: term -> its senses with their weight in the lexicon; `neighbours`: see `related_terms`."""
    senses = {term: sorted(found, key=lambda s: (-found[s], s))[:MAX_SENSES] for term, found in candidates.items()}
    if not senses:
        return {}
    definitions = {(s, lang_of[t]): lexicon.describe(s, lang_of[t]) for t, found in senses.items() for s in found}
    vectors = _encode_once([*definitions.values(), *(text for t in senses for text in contexts[t])], encode)
    used = {t: np.mean([vectors[text] for text in contexts[t]], axis=0) for t in senses}
    everything = np.mean(list(used.values()), axis=0)

    close = {}
    for term, found in senses.items():
        definition = np.array([vectors[definitions[s, lang_of[term]]] for s in found])
        close[term] = definition @ (used[term] - COMMON_FIT * everything)
        close[term] -= close[term].mean()
    spread = np.concatenate(list(close.values())).std() or 1.0  # every encoder has its own scale
    fit = {
        term: SPREAD * close[term] / spread + USUAL * np.log([candidates[term][s] for s in found])
        for term, found in senses.items()
    }

    score = fit
    for _ in range(_ROUNDS):  # every round uses what the previous one thinks of the neighbours
        likely = {t: _softmax(s) for t, s in score.items()}
        score = {}
        for term, found in senses.items():
            support, total = np.zeros(len(found)), 0.0
            for other, weight in neighbours.get(term, ()):
                if other in senses:
                    shared = [[lexicon.shared_information(a, b) for b in senses[other]] for a in found]
                    support += weight * np.max(np.array(shared) * likely[other], axis=1)
                    total += weight
            score[term] = fit[term] + (COHERENCE * support / total if total else 0.0)
    out = {}
    for term, found in senses.items():
        likely = dict(zip(found, map(float, _softmax(score[term]))))
        out[term] = dict(sorted(likely.items(), key=lambda item: -item[1]))
    return out


def related_terms(chunks: Mapping[str, set]) -> dict[str, list[tuple[str, float]]]:
    """For every term those that share its chunks more often than by chance, with a weight."""
    in_chunk = defaultdict(list)
    for term, found in chunks.items():
        for chunk in found:
            in_chunk[chunk].append(term)
    together = Counter(pair for terms in in_chunk.values() for pair in combinations(sorted(terms), 2))
    related = defaultdict(list)
    for (a, b), count in together.items():
        surprise = math.log(count * len(in_chunk) / (len(chunks[a]) * len(chunks[b])))
        if count >= 2 and surprise > 0:
            weight = surprise * math.log(1 + count)
            related[a].append((b, weight))
            related[b].append((a, weight))
    return {term: sorted(found, key=lambda f: (-f[1], f[0]))[:NEIGHBOURS] for term, found in related.items()}


def _softmax(scores: np.ndarray) -> np.ndarray:
    raised = np.exp((scores - scores.max()) / TEMPERATURE)
    return raised / raised.sum()


def _encode_once(texts: list[str], encode: Callable[[list[str]], np.ndarray]) -> dict[str, np.ndarray]:
    unique = list(dict.fromkeys(texts))
    return dict(zip(unique, encode(unique)))
