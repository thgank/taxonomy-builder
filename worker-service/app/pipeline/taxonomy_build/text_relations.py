"""
Is-a relations that the collection itself states.

- Hearst patterns: "vehicles such as cars" -> (vehicle, car)
- head nouns of the terms: (network, neural network)
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from app.pipeline.lexicon import lemmatizer
from app.pipeline.noun_phrases import Name, noun_phrases, parse, word_usage
from app.pipeline.relation_patterns import TRIGGER_RE, linked_terms
from app.pipeline.term_extraction_spacy import load_spacy

# How often a pattern is right, from about 250 English and Russian pairs checked by hand (a debatable pair
# counts as half).
RELIABILITY = {
    "kind_of": 0.85,
    "is_a": 0.8,
    "like": 0.8,
    "such_as": 0.7,
    "and_other": 0.65,
    "including": 0.65,
    "include": 0.65,
}
MAX_SNIPPET = 400
_SENTENCE_RE = re.compile(r"\n+|(?<=[.!?])(?<!e\.g\.)(?<!i\.e\.)\s+(?=[^\W\d_a-zа-яёәғқңөұүһі])")


def pattern_pairs(lang_groups: dict[str, list[Any]], concepts: Iterable[Any]) -> list[dict]:
    known = _by_spelling(concepts)
    found: dict[tuple[str, str], dict[str, dict]] = defaultdict(dict)  # pair -> document -> its best evidence

    def find_term(name: Name) -> str | None:
        return known.get(name.text.lower())

    for lang, chunks in lang_groups.items():
        sentences = [(c, s) for c in chunks for s in _SENTENCE_RE.split(c.text or "") if TRIGGER_RE.search(s)]
        parsed = list(parse((s for _, s in sentences), load_spacy(lang)))
        usage = word_usage(parsed, lang, dictionary_form=lemmatizer(lang))
        for (chunk, sentence), tokens in zip(sentences, parsed):
            for parent, child, relation in linked_terms(tokens, noun_phrases(tokens, lang, usage), lang, find_term):
                if parent.lower().endswith(f" {child.lower()}"):
                    continue  # "machine learning ... and other kinds of learning"
                evidence = {
                    "method": "hearst",
                    "pattern": relation.pattern,
                    "confidence": RELIABILITY[relation.pattern],
                    "chunk_id": str(chunk.id),
                    "snippet": _snippet(sentence, *sorted((tokens[p.start].start for p in relation[:2]))),
                }
                in_document = found[parent, child].setdefault(str(chunk.document_id), evidence)
                if in_document["confidence"] < evidence["confidence"]:
                    found[parent, child][str(chunk.document_id)] = evidence

    pairs = []
    for (parent, child), by_document in found.items():
        doubt = 1.0
        for evidence in by_document.values():
            doubt *= 1 - evidence["confidence"]
        score = round(1 - doubt, 4)
        best = max(by_document.values(), key=lambda e: e["confidence"])
        evidence = best | {"confidence": score, "documents": len(by_document)}
        pairs.append({"hypernym": parent, "hyponym": child, "score": score, "evidence": evidence})
    return pairs


def shorter_names(concepts: Iterable[Any]) -> dict[str, list[str]]:
    """Every term without its modifiers, the longest name first: "neural language model" -> "language model", "model"."""
    concepts = list(concepts)
    russian = [c.canonical for c in concepts if (c.lang or "")[:2] == "ru"]
    russian_names = _russian_names(russian) if russian else {}
    return {
        c.canonical: russian_names.get(c.canonical, []) if (c.lang or "")[:2] == "ru" else _suffixes(c.canonical)
        for c in concepts
    }


def head_terms(concepts: Iterable[Any], names: dict[str, list[str]]) -> dict[str, list[str]]:
    """Which of the shorter names are terms themselves."""
    known = _by_spelling(concepts)
    heads: dict[str, list[str]] = {}
    for label, shorter in names.items():
        found = ((name, known.get(name.lower())) for name in shorter)
        heads[label] = [
            term
            for name, term in found
            if term is not None and term != label and not (_inside_proper_name(label, name) and term != name.lower())
        ]
    return heads


def _snippet(sentence: str, start: int, end: int) -> str:
    """The sentence, or its part around the relation if it is a long one."""
    left = max(0, min(start, (start + end - MAX_SNIPPET) // 2)) if len(sentence) > MAX_SNIPPET else 0
    return " ".join(sentence[left : left + MAX_SNIPPET].split())


def _by_spelling(concepts: Iterable[Any]) -> dict[str, str]:
    """Any spelling in lower case -> label. A label always means its own concept."""
    concepts = list(concepts)
    spelled = {form.lower(): c.canonical for c in concepts for form in c.surface_forms or ()}
    return spelled | {c.canonical.lower(): c.canonical for c in concepts}


def _suffixes(label: str) -> list[str]:
    words = label.split(" ")
    return [" ".join(words[i:]) for i in range(1, len(words))]


def _russian_names(labels: list[str]) -> dict[str, list[str]]:
    """The head comes first when a genitive follows it: "обработка языка" is a kind of "обработка"."""
    nlp = load_spacy("ru")
    if nlp is None:
        return {}
    names = {}
    for label, tokens in zip(labels, parse(labels, nlp)):
        phrases = noun_phrases(tokens, "ru")
        if phrases and phrases[0].start == 0:
            shorter = [name.text for name in phrases[0].names if name.text != label]
            names[label] = shorter or label.split()[1:][-1:]  # "Древний Рим" is one name, but its head tells that it is a place
    return names


def _inside_proper_name(label: str, name: str) -> bool:
    """ "North America" is not a kind of "America", although an "Atlantic Ocean" is an "ocean"."""
    before = label[: -len(name)].split()
    return label.endswith(name) and bool(before) and before[-1][0].isupper() and name[0].isupper()
