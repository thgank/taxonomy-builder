"""
Noun lexicon: which classes of things there are and which class belongs to which.

85 thousand senses of Open English WordNet with their definitions and is-a hierarchy, named in English,
Russian and Kazakh. The data is built by scripts/build_lexicon.py, see app/resources/README.md.
"""
from __future__ import annotations

import gzip
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from functools import cached_property, lru_cache
from pathlib import Path

from app.pipeline.noun_phrases import kazakh_bases
from app.pipeline.term_extraction_constants import STOPWORDS
from app.pipeline.term_extraction_methods import russian_morphology

LEXICON_PATH = Path(__file__).resolve().parents[1] / "resources" / "lexicon.tsv.gz"
LANGUAGES = ("en", "ru", "kk")
_KAZAKH_PLURAL_RE = re.compile(r"(.*\w{2})[лдт][ае]р")
_LOANWORD_LETTERS = 5  # shorter Russian words often mean something else in Kazakh
_USUAL_NAME = 0.7  # share of the votes of the best name that a name of a class must have
_WORD_RE = re.compile(r"[^\W\d_]+(?:-[^\W\d_]+)*")

# The top categories: number of the lexicographer file of WordNet -> its most general class.
CATEGORY_ROOTS = {
    4: "act", 5: "animal", 6: "artifact", 7: "attribute", 8: "body part", 9: "cognition", 10: "communication",
    11: "event", 12: "feeling", 13: "food", 14: "group", 15: "location", 16: "motivation", 17: "natural object",
    18: "person", 19: "phenomenon", 20: "plant", 21: "possession", 22: "process", 23: "measure", 24: "relation",
    25: "shape", 26: "state", 27: "substance", 28: "time",
}  # fmt: skip
SUPERNATURAL = 29  # gods and angels: no file of their own, WordNet has them among people
_GENERAL = 3  # the file with the classes above the categories
_CATEGORY_OF_GENERAL = {
    "abstraction": 9, "article": 6, "cell": 8, "life": 17, "living thing": 17, "matter": 27, "nutrient": 27, "organism": 17,
    "psychological feature": 9, "social relation": 24, "space": 7, "substance": 27,
}  # fmt: skip
ROOT_CATEGORY = 0
# The files of animals and plants also hold their parts, products and groups (wing, timber, genus) and microbes.
_LIVING = (5, 20)
_BODY_PART = 8
# Classes with a name that means something else in everyday language, or nothing at all.
_UNUSABLE = frozenset(
    {
        (4, "change"), (4, "position"), (4, "group action"), (6, "instrumentality"), (6, "way"), (6, "part"), (6, "support"),
        (6, "restraint"), (6, "area"), (6, "work"), (6, "surface"), (6, "covering"), (7, "good"), (7, "position"),
        (7, "quality"), (9, "content"), (9, "idea"), (9, "kind"), (9, "process"), (9, "thinking"), (10, "message"), (10, "matter"), (10, "indication"),
        (10, "evidence"), (11, "happening"), (14, "social group"), (14, "class"), (14, "order"), (14, "family"),
        (14, "series"), (14, "people"), (15, "point"), (15, "line"), (15, "center"), (15, "seat"), (15, "extremity"),
        (17, "part"), (17, "thing"), (17, "unit"), (17, "covering"), (18, "actor"), (18, "adult"), (18, "unfortunate"),
        (19, "weather"), (21, "outgo"), (24, "part"), (26, "being"), (27, "material"),
    }
)  # fmt: skip


class Lexicon:
    """Senses are numbered by their row."""

    def __init__(self, rows: Iterable[str]) -> None:
        self.file: list[int] = []
        self.parents: list[tuple[int, ...]] = []
        self.below: list[int] = []
        self.single: set[int] = set()  # Asia, Newton, the Renaissance: there are no kinds of them
        self.gloss: list[str] = []
        self._examples: list[str] = []  # the definition followed by sentences with the word
        self.names: dict[str, list[list[str]]] = {lang: [] for lang in LANGUAGES}  # the usual name first
        self.class_names: dict[str, list[list[str]]] = {lang: [] for lang in LANGUAGES}  # those that fit a class
        self._index: dict[str, dict[str, dict[int, float]]] = {lang: defaultdict(dict) for lang in LANGUAGES}
        for sense, row in enumerate(rows):
            file, parents, below, english, gloss, *others = row.rstrip("\n").split("\t")
            self.file.append(int(file))
            self.parents.append(tuple(map(int, parents.split(","))) if parents else ())
            self.below.append(int(below or 0))
            if not below:
                self.single.add(sense)
            self.gloss.append(gloss.split('; "')[0])
            self._examples.append(gloss)
            # In the words that were reviewed a sense has its share in percent, in the others a guess.
            names, most_used = [], 0
            for name, number, uses, share in _items(english):
                names.append(name)
                most_used = max(most_used, int(uses or 0))
                if weight := float(share) if share else math.sqrt(int(uses or 0) + 0.5 / int(number or 1)):
                    self._index["en"][name.lower()][sense] = weight
            self.names["en"].append(names)
            self.class_names["en"].append(names[:1])  # the other ones are often misleading
            for lang, column in zip(LANGUAGES[1:], others):
                votes = {}
                for name, count, share, _ in _items(column):
                    votes[name] = float(count)
                    if weight := float(share) if share else votes[name] * math.sqrt(most_used + 0.5):
                        known = self._index[lang][name.lower()]
                        known[sense] = max(weight, known.get(sense, 0.0))
                self.names[lang].append(list(votes))
                self.class_names[lang].append([name for name in votes if votes[name] >= _USUAL_NAME * max(votes.values())])
        self._add_loanwords()

    def _add_loanwords(self) -> None:
        """Kazakh texts use many Russian words as they are: "планета", "мембрана"."""
        own = self._index["kk"]
        borrowed = {n: s for n, s in self._index["ru"].items() if len(n) >= _LOANWORD_LETTERS and " " not in n and n not in own}
        for names in (self.names, self.class_names):
            for kazakh, russian in zip(names["kk"], names["ru"]):
                kazakh += [name for name in russian if name.lower() in borrowed]
        own |= borrowed
        for name, senses in borrowed.items():  # "режиссер" is as right as "режиссёр"
            own.setdefault(name.replace("ё", "е"), senses)

    def name(self, sense: int) -> str:
        return self.names["en"][sense][0]

    def senses(self, spellings: Iterable[str], lang: str) -> dict[int, float]:
        """Senses of the first spelling that is a word of the lexicon, with their weight: how usual they are."""
        form = self.dictionary_form(spellings, lang) or ""
        found = self._index[lang].get(form, {})
        if lang == "ru" and form.endswith(("ы", "и")):  # "рыбы" is a sign of the zodiac and also the plural of "рыба"
            for base in _russian_bases(form):
                found = self._index[lang].get(base, {}) | found
        return found

    def exact(self, word: str, lang: str) -> dict[int, float]:
        return self._index[lang].get(word.lower(), {})

    def dictionary_form(self, spellings: Iterable[str], lang: str) -> str | None:
        """The first spelling that is a word of the lexicon, without its ending if needed."""
        words = self._index.get(lang, {})
        return next((form for text in spellings for form in _forms(text, lang) if form in words), None)

    def is_word(self, word: str) -> bool:
        return any(word in words for words in self._index.values())

    def is_proper_name(self, sense: int, word: str, lang: str) -> bool:
        low = word.lower()
        return any(name.lower() == low and name != low for name in self.names[lang][sense])

    @cached_property
    def _category_roots(self) -> dict[int, int]:
        """The most general sense of every category -> the category."""
        roots = {}
        for sense, file in enumerate(self.file):
            if file == _GENERAL:
                for category, name in CATEGORY_ROOTS.items():
                    if self.name(sense) == name:  # there are two substances, the general one is above the other
                        roots[category] = max(sense, roots.get(category, sense), key=lambda s: -self.below[s])
            elif file == 18 and self.name(sense) == "spiritual being":
                roots[SUPERNATURAL] = sense
            elif file == 18 and self.name(sense) == "actor" and any(self.name(p) == "causal agent" for p in self.parents[sense]):
                roots["roles"] = sense  # users, players and other people named by what they do
        return {sense: 18 if category == "roles" else category for category, sense in roots.items()}

    @lru_cache(maxsize=None)
    def classes(self, sense: int) -> tuple[tuple[int, ...], int]:
        """The classes above a sense inside its category, the nearest first, and the category."""
        roots, file = self._category_roots, self.file[sense]
        if sense in roots:
            return (), roots[sense]
        if file == _GENERAL:
            return (), _CATEGORY_OF_GENERAL.get(self.name(sense), ROOT_CATEGORY)
        parents = self.parents[sense]
        if (same := next((p for p in parents if self.file[p] == file and p not in roots), None)) is not None:
            above, category = self.classes(same)
            return (same, *above), category
        if (root := next((p for p in parents if p in roots), None)) is not None:
            return (), roots[root]
        if file in _LIVING and parents:
            organism = tuple(p for p in parents if self.name(p) == "organism")
            others = [self.classes(p)[1] for p in parents]
            return organism, _BODY_PART if _BODY_PART in others else others[0]
        return (), file

    def roots(self, category: int) -> list[int]:
        """The most general senses of a category."""
        return [sense for sense, number in self._category_roots.items() if number == category]

    def is_usable(self, sense: int) -> bool:
        """Can the sense be shown as a class?"""
        return (self.file[sense], self.name(sense)) not in _UNUSABLE

    def information(self, sense: int) -> float:
        """How specific a sense is: 0 for the class of everything, 1 for a sense with nothing below it."""
        return 1 - math.log(1 + self.below[sense]) / math.log(1 + len(self.file))

    @lru_cache(maxsize=500_000)  # the pairs of a few large collections, about 100 MB
    def shared_information(self, a: int, b: int) -> float:
        """How specific the closest common class of two senses is (Resnik similarity)."""
        return max((self.information(s) for s in self._line(a) & self._line(b)), default=0.0)

    @lru_cache(maxsize=None)
    def _line(self, sense: int) -> frozenset[int]:
        return frozenset({sense}).union(*map(self._line, self.parents[sense]))

    def describe(self, sense: int, lang: str) -> str:
        """Names, class, definition and examples: the text that is compared with the sentences of a term."""

        def names(s: int, count: int) -> str:
            local = self.names[lang][s][:count] if lang != "en" else []
            return " / ".join(", ".join(found) for found in (local, self.names["en"][s][:count]) if found)

        above = next(iter(self.parents[sense]), None)
        return f"{names(sense, 4)}{f' ({names(above, 1)})' if above is not None else ''}: {self._examples[sense]}"


def _items(column: str) -> Iterator[list[str]]:
    """The name and up to three numbers, "" for those that are missing."""
    for item in column.split("|") if column else ():
        yield (item.split("~") + ["", "", ""])[:4]


def _forms(text: str, lang: str) -> Iterator[str]:
    """Ways a dictionary may write the text, the most likely first."""
    low = " ".join(text.lower().split())
    if lang == "kk":
        *before, last = low.split(" ")
        for word in (last, *kazakh_bases(last)):
            if plural := _KAZAKH_PLURAL_RE.fullmatch(word):  # "балықтар" is in the dictionary next to "балық"
                yield " ".join([*before, plural.group(1) + plural.group(1)[-1]])
                yield " ".join([*before, plural.group(1)])
            yield " ".join([*before, word])
            if word.endswith("л"):  # "модель" loses its soft sign before an ending: "моделі"
                yield " ".join([*before, f"{word}ь"])
        return
    forms = [low]
    if lang == "ru" and " " not in low:
        forms += _russian_bases(low)
    elif lang == "en" and not low.endswith("ss"):
        for ending, base in (("ies", "y"), ("es", ""), ("s", "")):
            if low.endswith(ending) and len(low) > len(ending) + 2:
                forms.append(low[: -len(ending)] + base)
    yield from forms
    for form in forms:
        if "-" in form or " " in form:
            words = form.replace("-", " ").split()
            yield from (" ".join(words), "-".join(words), "".join(words))


def _russian_bases(word: str) -> list[str]:
    try:
        return [p.normal_form for p in russian_morphology().parse(word) if p.tag.POS == "NOUN"]
    except ImportError:  # it comes with the Russian spaCy model
        return []


class Usage:
    """How often the texts use a word or a phrase, whatever its endings are."""

    def __init__(self, texts: Iterable[str], lang: str, lexicon: Lexicon) -> None:
        self._text = " ".join(texts).lower()
        self._endings = 9 if lang == "kk" else 4  # letters that an ending may have
        self._words: Counter = Counter()
        for word, count in Counter(_WORD_RE.findall(self._text)).items():
            if word not in STOPWORDS:  # the pronoun "бұл" is also a fabric
                self._words[lexicon.dictionary_form([word], lang)] += count
        self._phrases: dict[str, int] = {}

    def __call__(self, name: str) -> int:
        words = name.lower().split()
        if len(words) == 1:
            return self._words[words[0]]
        if name not in self._phrases:
            forms = r"\s+".join(rf"{re.escape(word[:max(3, len(word) - 2)])}\w{{0,{self._endings}}}" for word in words)
            self._phrases[name] = len(re.findall(rf"\b{forms}\b", self._text))
        return self._phrases[name]


def lemmatizer(lang: str) -> Callable[[str], str | None]:
    """Finds the dictionary form of a word, None if the word is unknown."""
    lexicon = load_lexicon()
    return lambda word: lexicon.dictionary_form([word], lang)


@lru_cache(maxsize=1)
def load_lexicon() -> Lexicon:
    with gzip.open(LEXICON_PATH, "rt", encoding="utf-8") as rows:
        return Lexicon(rows)
