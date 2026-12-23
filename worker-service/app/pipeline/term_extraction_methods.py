"""
Term candidates: every noun phrase of a collection with its spellings and mentions.

"LLM", "LLMs", "large language models" and "Large-Language Model" are one term.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from os.path import commonprefix

from app.pipeline.noun_phrases import Phrase, Token, kazakh_nominative

Key = tuple[str, ...]
_WORD_SPLIT_RE = re.compile(r"[ -]")
_RUSSIAN_RE = re.compile(r"[а-яё]", re.IGNORECASE)


@dataclass
class Term:
    key: Key
    lang: str = "en"
    forms: Counter = field(default_factory=Counter)  # (spelling, rank of the form) -> mentions
    mentions: list[tuple[int, int, int]] = field(default_factory=list)  # chunk number, start and end offset
    longer: Counter = field(default_factory=Counter)  # longer terms that this one was a part of
    singular: bool = False  # the texts use the singular of the head noun, even if not in this term
    is_word: Callable[[str], bool] = lambda word: False  # is it a dictionary form?

    def absorb(self, other: Term) -> None:
        self.forms.update(other.forms)
        self.mentions += other.mentions
        self.longer.update(other.longer)

    @property
    def label(self) -> str:
        """The dictionary form, in lower case unless the texts capitalise it: "robot", "NASA mission"."""
        forms = {f: n for f, n in self.forms.items() if len(_WORD_SPLIT_RE.split(f[0])) == len(self.key)} or self.forms
        total = sum(forms.values())
        by_rank: dict[int, Counter] = defaultdict(Counter)
        for (text, rank), count in forms.items():
            by_rank[rank][text] += count
        rank = max(r for r, texts in by_rank.items() if texts.total() >= 0.02 * total)
        text = min(by_rank[rank], key=lambda t: (-by_rank[rank][t], t))
        if sum(n for (form, _), n in forms.items() if form.islower()) >= 0.1 * total:
            text = text.lower()
        if len(self.key) == 1 and self.is_word(self.key[0]) and not self.is_word(text.lower()):
            kept = len(commonprefix([text.lower(), self.key[0]]))  # as written: "Земл" + "я"
            return text[:kept] + self.key[0][kept:]
        last = _WORD_SPLIT_RE.split(text)[-1]
        if rank == 0 and self.lang == "kk" and kazakh_nominative(last, self.key[-1]) != last:
            return text[: -len(last)] + kazakh_nominative(last, self.key[-1])
        if rank == 0 and self.lang == "ru" and _RUSSIAN_RE.search(text):
            return nominative(text)
        if rank == 0 and last.endswith("s") and not last.endswith("ics"):
            if last[:-1].isupper():  # "SVMs"
                return text[:-1]
            if last.islower() and self.singular:
                return text[: -len(last)] + self.key[-1]
        return text

    @property
    def spellings(self) -> list[str]:
        """All spellings, the most frequent first; those that differ only in case are given once."""
        counts: Counter = Counter()
        for (text, _), count in self.forms.items():
            counts[text] += count
        unique: dict[str, str] = {}
        for text in sorted(counts, key=lambda t: (-counts[t], t)):
            unique.setdefault(text.lower(), text)
        return list(unique.values())


@lru_cache(maxsize=1)
def russian_morphology():
    import pymorphy3  # comes with the Russian spaCy model

    return pymorphy3.MorphAnalyzer()


def nominative(text: str) -> str:
    """ "нервной системы" -> "нервная система". The words after the head noun keep their form."""
    try:
        morphology = russian_morphology()
    except ImportError:
        return text
    words = text.split()
    forms = []  # for each word up to the head noun: its reading in every (case, number)
    for word in words:
        readings = {(p.tag.case, p.tag.number): p for p in reversed(morphology.parse(word)) if p.tag.case not in (None, "nomn")}
        forms.append(readings)
        if any(p.tag.POS == "NOUN" for p in readings.values()):
            break
    agreed = [k for k in forms[-1] if all(k in readings for readings in forms)]
    if not agreed:
        return text
    best = max(agreed, key=lambda k: sum(readings[k].score for readings in forms))
    gender = forms[-1][best].tag.gender if best[1] == "sing" else None  # "пассажирского" is masculine or neuter
    for i, readings in enumerate(forms):
        form = readings[best].inflect({"nomn", gender} if gender else {"nomn"})
        if form is not None:
            kept = len(commonprefix([words[i].lower(), form.word]))  # as written: "ВИЧ-инфекц" + "ия"
            words[i] = words[i][:kept] + form.word[kept:]
    return " ".join(words)


class TermIndex:
    """Terms by key. `resolve` maps an abbreviation or another spelling to the key it is stored under."""

    def __init__(
        self,
        parsed: list[list[Token]],
        phrases: list[list[Phrase]],
        langs: list[str],
        is_word: Callable[[str], bool] = lambda word: False,
    ) -> None:
        self._same = find_abbreviations(parsed, phrases)
        self.terms: dict[Key, Term] = {}
        self._wider: dict[Key, list[Key]] = {}
        for number, (tokens, found, lang) in enumerate(zip(parsed, phrases, langs)):
            for phrase in found:
                self._add(number, tokens, phrase, lang)
        singular = {text.lower() for term in self.terms.values() for text, rank in term.forms if rank == 2}
        for key, term in self.terms.items():
            term.singular = key[-1] in singular
            term.is_word = is_word
        self._merge_spellings()

    def resolve(self, key: Key) -> Key:
        while key in self._same:
            key = self._same[key]
        return key

    def wider(self, key: Key) -> list[Key]:
        """Shorter names of the same head, the longest first: large language model -> language model, model."""
        found = (self.resolve(k) for k in self._wider.get(key, ()))
        return [k for k in found if k != key]

    def _add(self, number: int, tokens: list[Token], phrase: Phrase, lang: str) -> None:
        whole = phrase.names[0]
        for names in (phrase.names, *phrase.inner):
            for i, name in enumerate(names):
                key = self.resolve(name.key)
                term = self.terms.get(key) or self.terms.setdefault(key, Term(key, lang))
                last = tokens[name.end - 1]
                term.forms[name.text, name.rank] += 1
                term.mentions.append((number, tokens[name.start].start, last.start + len(last.text)))
                if i:
                    term.longer[self.resolve(names[0].key)] += 1
                elif names is not phrase.names and whole.start <= name.start and name.end <= whole.end:
                    term.longer[self.resolve(whole.key)] += 1
                if i + 1 < len(names):
                    self._wider.setdefault(key, [n.key for n in names[i + 1 :]])

    def _merge_spellings(self) -> None:
        """fine-tuning = fine tuning = finetuning."""
        spelled: dict[str, list[Key]] = defaultdict(list)
        for key in sorted(self.terms, key=lambda k: (-len(self.terms[k].mentions), k)):
            spelled["".join(key)].append(key)
        for main, *others in spelled.values():
            for other in others:
                self.terms[main].absorb(self.terms.pop(other))
                self._same[other] = main


def find_abbreviations(parsed: list[list[Token]], phrases: list[list[Phrase]]) -> dict[Key, Key]:
    """ "large language models (LLMs)" -> {("llm",): ("large", "language", "model")}."""
    found: dict[Key, Counter] = defaultdict(Counter)
    for tokens, in_chunk in zip(parsed, phrases):
        ending_at = {p.end: p for p in in_chunk}
        for phrase in in_chunk:
            a, b = phrase.start, phrase.end
            if b - a != 1 or not (0 < a and b < len(tokens) and tokens[a - 1].text == "(" and tokens[b].text == ")"):
                continue
            short = tokens[a].text.removesuffix("s")
            long = ending_at.get(a - 1)
            if long is None or not (2 <= len(short) <= 7 and short.isupper()):
                continue
            for name in long.names:
                if [w[:1].upper() for w in _WORD_SPLIT_RE.split(name.text)] == list(short):
                    found[phrase.names[0].key][name.key] += 1
                    break
    capitals = Counter()  # "LAMP" may be a program, but a "lamp" is not
    for name in (name for in_chunk in phrases for p in in_chunk for names in (p.names, *p.inner) for name in names):
        if name.key in found:
            capitals[name.key] += 1 if name.text.removesuffix("s").isupper() else -1
    return {short: longs.most_common(1)[0][0] for short, longs in found.items() if capitals[short] > 0}
