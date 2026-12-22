"""
Noun phrases: the single source of term candidates and of the slots that relation patterns match.

With a spaCy model, phrases come from part-of-speech tags (one pass, no parser, no NER). Without
one (Kazakh, or a model that is not installed) they are runs of words between stopwords and
punctuation, which is noisier and relies on the frequency filters further down.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator
from typing import Any, NamedTuple

from app.pipeline.term_extraction_constants import NAMING_MODIFIERS, RELATION_NOUNS, STOPWORDS, WEAK_MODIFIERS

MAX_WORDS = 4
_BOUNDARIES = STOPWORDS | WEAK_MODIFIERS | RELATION_NOUNS  # these end a phrase when there are no tags
_WORD_OR_MARK_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)*|\n+|[^\w\s]", re.UNICODE)
_PLURAL_ACRONYM_RE = re.compile(r"[A-Z][A-Z0-9]+s")
_VERB_CONTEXT = {"AUX", "PRON", "NOUN", "PROPN", "PART", "ADV"}
# Endings that Kazakh nouns add one after another: plural, possessive, case, and "-ғы" of adjectives.
_KAZAKH_CASE = r"(?:[ндт]?[ыі]ң|[ндт][ыі]|н|[ғгқк][ае]|н[ае]|н?[дт][ае]|[дтн][ае]н|[мбп]ен)?(?:[ғг][ыі])?"
_KAZAKH_ENDINGS_RE = re.compile(rf"((?:[лдт][ае]р)?(?:с?[ыі])?){_KAZAKH_CASE}")
KAZAKH_PLURAL_RE = re.compile(rf"\w{{2,}}[лдт][ае]р(?:[ыі])?{_KAZAKH_CASE}")
# Participles and finite verbs. Loan words such as "эстроген" are not among them.
_KAZAKH_VERB_RE = re.compile(r"\w{3,}(?:[ғқ]ан|(?<![оаи])[гк]ен|[аей]т[ыі]н|[ае]д[ыі]|[мбп][ае]йд[ыі])")
_KAZAKH_SOFTENED = {"ғ": "қ", "г": "к", "б": "п"}  # "шаруашылық" + "ы" = "шаруашылығы"


class Token(NamedTuple):
    text: str
    lemma: str
    pos: str  # universal tag, "" when no model is available
    number: str = ""  # Sing / Plur
    case: str = ""  # Nom / Gen / ...
    participle: bool = False  # past participle, may modify a noun
    space: bool = True  # followed by whitespace
    start: int = 0  # offset in the text


class Name(NamedTuple):
    key: tuple[str, ...]  # lemmas, hyphens dropped: "Few-shot prompts" -> ("few", "shot", "prompt")
    text: str  # as written
    # Closeness to the dictionary form: 2 singular (nominative in Russian and Kazakh), 1 nominative plural, 0 other
    rank: int
    start: int  # token span
    end: int


class Phrase(NamedTuple):
    start: int
    end: int
    names: tuple[Name, ...]  # the phrase, then shorter names of the same head: a b c, b c, c
    inner: tuple[tuple[Name, ...], ...]  # phrases inside it that have another head
    plural: bool


class Usage(NamedTuple):
    """How the whole corpus uses a word. It settles what the tagger decides differently every time."""

    gerunds: frozenset[tuple[str, str]] = frozenset()  # ("machine", "learning"): mostly a noun
    common: dict[str, str] = {}  # common nouns with their lemma: "models" -> "model"; any word if there are no tags
    names: frozenset[str] = frozenset()  # words that are mostly proper names: "windows", "nations"
    fixed: frozenset[tuple[str, ...]] = frozenset()  # ("large", "language", "model"): "large" is a part of the name
    bare: frozenset[str] = frozenset()  # untagged words that are frequent and never take an ending
    lemmas: dict[str, str] = {}  # lemmas that the tagger got wrong: "кометы" -> "комета"


# -- Tokens ---------------------------------------------------------------------------------------


def parse(texts: Iterable[str], nlp: Any) -> Iterator[list[Token]]:
    if nlp is None:
        for text in texts:
            yield _plain_tokens(text)
        return
    for doc in nlp.pipe(texts, batch_size=128):
        yield [
            Token(
                t.text,
                t.lemma_.lower(),
                t.pos_,
                (t.morph.get("Number") or [""])[0],
                (t.morph.get("Case") or [""])[0],
                "Part" in t.morph.get("VerbForm") and "Pres" not in t.morph.get("Tense"),
                bool(t.whitespace_),
                t.idx,
            )
            for t in doc
        ]


def _plain_tokens(text: str) -> list[Token]:
    return [
        Token(m.group(), m.group().lower(), "", space=text[m.end() : m.end() + 1].isspace(), start=m.start())
        for m in _WORD_OR_MARK_RE.finditer(text)
    ]


def is_name_list(tokens: list[Token]) -> bool:
    """Author and affiliation blocks: more than half of the words are proper names."""
    words = [t.pos for t in tokens if t.text[0].isalpha()]
    return 2 * words.count("PROPN") > len(words)


def kazakh_bases(word: str) -> Iterator[str]:
    """What a Kazakh word may be without its endings, the longest first."""
    for size in range(len(word) - 1, 1, -1):
        if _KAZAKH_ENDINGS_RE.fullmatch(word, size):
            last = word[size - 1]
            yield word[:size] + last  # "металл" + "дар" = "металдар"
            yield word[:size]
            if last in _KAZAKH_SOFTENED:
                yield word[: size - 1] + _KAZAKH_SOFTENED[last]


def kazakh_nominative(word: str, base: str) -> str:
    """The word without its case ending: "аудандарына" (to its districts) -> "аудандары" (its districts)."""
    size = next((n for n in (len(base), len(base) - 1) if _KAZAKH_ENDINGS_RE.fullmatch(word, n)), None)
    return word if size is None else word[: _KAZAKH_ENDINGS_RE.fullmatch(word, size).end(1)]


def word_usage(
    parsed: Iterable[list[Token]],
    lang: str,
    fuzz_threshold: int = 85,
    dictionary_form: Callable[[str], str | None] = lambda word: None,
) -> Usage:
    """`fuzz_threshold` is how close (percent) an untagged word must be to a shorter one to count as its form.

    `dictionary_form` finds the lemma of a word in a dictionary.
    """
    gerunds: dict[tuple[str, str], Counter] = defaultdict(Counter)
    nouns: dict[str, Counter] = defaultdict(Counter)
    untagged: Counter = Counter()
    named: Counter = Counter()
    pairs: Counter = Counter()
    for tokens in parsed:
        left = before = None
        for token in tokens:
            if token.pos in ("NOUN", "PROPN"):
                nouns[token.text.lower()][token.lemma if token.pos == "NOUN" else None] += 1
            if token.text.endswith("ing") and token.pos in ("NOUN", "PROPN", "VERB"):
                if left is not None and left.pos in ("NOUN", "PROPN", "ADJ"):
                    gerunds[left.text.lower(), token.text.lower()][token.pos != "VERB"] += 1
            if not token.pos:
                untagged[token.lemma] += 1
            elif token.pos in ("NOUN", "PROPN") and left is not None and left.pos in ("NOUN", "PROPN", "ADJ"):
                pairs[left.lemma, token.lemma] += 1
                if before is not None and before.lemma in NAMING_MODIFIERS:
                    named[before.lemma, left.lemma, token.lemma] += 1
            before, left = left, token
    names = frozenset(word for word, seen in nouns.items() if 2 * seen[None] > seen.total())
    common = {}
    for word, seen in nouns.items():
        del seen[None]
        if seen:
            common[word] = seen.most_common(1)[0][0]
    lemmas = {}
    if lang == "ru":  # the tagger may leave a plural or an oblique case as it is
        for word in nouns:
            tagged = common.get(word, word)
            if (lemma := dictionary_form(word)) and dictionary_form(tagged) != tagged:
                common[word] = lemmas[word] = lemma
    for word in untagged:
        if lemma := dictionary_form(word):
            common[word] = lemma
            continue
        size = len(word)
        if lang == "kk":
            bases = (word[:n] for n in range(3, size) if _KAZAKH_ENDINGS_RE.fullmatch(word, n))
        else:
            bases = (word[:n] for n in range(4, size) if 200 * n >= fuzz_threshold * (size + n))
        common[word] = next((base for base in bases if base in untagged), word)  # the shortest: "энергиясының" -> "энергия"
    forms = Counter(common[word] for word in untagged)
    bare = frozenset(
        word for word, count in untagged.items() if count >= 5 and forms[common[word]] == 1 and not dictionary_form(word)
    )
    return Usage(
        gerunds=frozenset(pair for pair, seen in gerunds.items() if seen[True] > seen[False]),
        common=common,
        names=names,
        fixed=frozenset(name for name, count in named.items() if count >= 5 and count >= 0.2 * pairs[name[1:]]),
        bare=bare,
        lemmas=lemmas,
    )


# -- Phrases --------------------------------------------------------------------------------------


def noun_phrases(tokens: list[Token], lang: str, usage: Usage = Usage()) -> list[Phrase]:
    words = _words(tokens)
    if not any(t.pos for t in tokens):
        return _plain_phrases(tokens, words, lang, usage)
    kinds = [_kind(tokens, a, b, usage.gerunds) for a, b in words]
    make = _russian_phrase if lang == "ru" else _english_phrase
    out: list[Phrase] = []
    i = 0
    while i < len(words):
        j = i
        while j < len(words) and kinds[j]:
            j += 1
        cited = j < len(words) and tokens[words[j][0]].text.lower() == "et"  # "Smith et al."
        out.extend(make(tokens, run, usage) for run in _split_at_verbs(tokens, words[i:j], kinds[i:j], usage) if not cited)
        i = j + 1
    return out


def _words(tokens: list[Token]) -> list[tuple[int, int]]:
    """Token spans of words; parts glued with hyphens ("first-person") are one word."""
    out, i, n = [], 0, len(tokens)
    while i < n:
        j = i + 1
        while (
            j + 1 < n
            and tokens[j].text == "-"
            and not tokens[j - 1].space
            and not tokens[j].space
            and tokens[i].text[0].isalnum()
            and tokens[j + 1].text[0].isalnum()
        ):
            j += 2
        out.append((i, j))
        i = j
    return out


def _kind(tokens: list[Token], a: int, b: int, gerunds: frozenset[tuple[str, str]]) -> str:
    """N noun, A modifier, V past participle (a modifier unless it follows a noun), "" neither."""
    last = tokens[b - 1]
    text = "".join(t.text for t in tokens[a:b])
    letters = sum(c.isalpha() for c in text)
    if len(text) < 2 or not letters or not last.text.replace("'", "").isalnum() or text.lower() in ("et", "al"):
        return ""
    if letters < 3 and any(c.isdigit() for c in text):
        return ""
    if last.pos in ("NOUN", "PROPN"):
        return "N"
    if b - a > 1 or last.pos == "ADJ":
        return "A"
    if last.pos == "VERB":
        if a and (tokens[a - 1].text.lower(), last.text.lower()) in gerunds:
            return "N"
        if last.participle:
            return "V"
    return ""


def _split_at_verbs(
    tokens: list[Token], words: list[tuple[int, int]], kinds: list[str], usage: Usage
) -> Iterator[list[tuple[int, int]]]:
    """Trim weak modifiers, then cut the run where a participle acts as a verb: "models trained on"."""
    a = 0
    while a < len(words) and kinds[a] == "A" and words[a][1] - words[a][0] == 1:
        start = words[a][0]
        if tokens[start].lemma not in WEAK_MODIFIERS or tuple(t.lemma for t in tokens[start : start + 3]) in usage.fixed:
            break
        a += 1
    if a < len(words) and kinds[a] == "V" and words[a][0] and tokens[words[a][0] - 1].pos in _VERB_CONTEXT:
        a += 1
    cuts = [x for x in range(a + 1, len(words)) if kinds[x] == "V" and kinds[x - 1] == "N"]
    for start, end in zip([a, *(x + 1 for x in cuts)], [*cuts, len(words)]):
        while end > start and kinds[end - 1] != "N":
            end -= 1
        if end > start:
            yield words[start:end]


def _name(tokens: list[Token], words: list[tuple[int, int]], rank: int, usage: Usage) -> Name:
    key = tuple(_lemma(t, usage) for a, b in words for t in tokens[a:b] if t.text != "-")
    text = " ".join("".join(t.text for t in tokens[a:b]) for a, b in words)
    return Name(key, text, rank, words[0][0], words[-1][1])


def _lemma(token: Token, usage: Usage) -> str:
    low = token.text.lower()
    if not token.pos:
        return usage.common.get(low, low)
    if low in usage.lemmas:
        return usage.lemmas[low]
    if token.pos == "VERB":
        return low
    if _PLURAL_ACRONYM_RE.fullmatch(token.text):
        return low[:-1]
    # "Language Models" in a heading is read as a proper name and keeps its plural.
    return usage.common.get(low, token.lemma) if token.pos == "PROPN" and low not in usage.names else token.lemma


def _cuts(tokens: list[Token], words: list[tuple[int, int]], usage: Usage) -> list[int]:
    """Where a phrase may lose its first words and still name a wider class.

    "World Health Organization" is an organization, but "North America" is not an "America" and
    "United Nations" is not a nation.
    """
    head = tokens[words[-1][1] - 1]
    first = max(0, len(words) - MAX_WORDS)
    if head.pos != "PROPN" or (head.number != "Plur" and head.text.lower() in usage.common):
        return list(range(first, len(words)))
    name = len(words) - 1
    while name > first and tokens[words[name - 1][0]].text[0].isupper():
        name -= 1
    return list(range(first, name + 1))


def _english_phrase(tokens: list[Token], words: list[tuple[int, int]], usage: Usage) -> Phrase:
    """The head is the last word, so every suffix names a wider class."""
    head = tokens[words[-1][1] - 1]
    low = head.text.lower()
    plural = (
        head.number == "Plur"
        or bool(_PLURAL_ACRONYM_RE.fullmatch(head.text))
        or (head.pos == "PROPN" and low not in usage.names and usage.common.get(low, low) != low)  # heading "Adapters"
    )
    names = tuple(_name(tokens, words[i:], 0 if plural else 2, usage) for i in _cuts(tokens, words, usage))
    return Phrase(words[0][0], words[-1][1], names, (), plural)


def _russian_phrase(tokens: list[Token], words: list[tuple[int, int]], usage: Usage) -> Phrase:
    """[adjectives noun] groups; the first one is the head, the next one may be its genitive."""
    groups: list[list[tuple[int, int]]] = [[]]
    for word in words:
        groups[-1].append(word)
        if tokens[word[1] - 1].pos in ("NOUN", "PROPN"):
            groups.append([])
    if not groups[-1]:
        groups.pop()
    named = []
    for group, following in zip(groups, [*groups[1:], []]):
        head = tokens[group[-1][1] - 1]
        rank = (2 if head.number == "Sing" else 1) if head.case == "Nom" else 0
        names = [_name(tokens, group[i:], rank, usage) for i in _cuts(tokens, group, usage)]
        if following and tokens[following[-1][1] - 1].case == "Gen" and len(group) + len(following) <= MAX_WORDS:
            names.insert(0, _name(tokens, group + following, rank, usage))
        named.append(tuple(names))
    plural = tokens[groups[0][-1][1] - 1].number == "Plur"
    return Phrase(words[0][0], words[-1][1], named[0], tuple(named[1:]), plural)


def _plain_rank(word: str, lang: str, usage: Usage, words: int) -> int:
    """How close the last word of a name is to its dictionary form, see Name.rank."""
    base = usage.common.get(word, word)
    if words > 1 and lang == "kk" and kazakh_nominative(word, base) == word:  # "күн жүйесі" keeps its possessive
        return 1 if KAZAKH_PLURAL_RE.fullmatch(word) else 2
    return 2 if word == base else 0


def _plain_phrases(tokens: list[Token], words: list[tuple[int, int]], lang: str, usage: Usage) -> list[Phrase]:
    """No tags: runs of words between stopwords and punctuation, any word may be a head.

    In Kazakh a noun takes endings, so a frequent word that never does is an adjective or an adverb.
    """
    out: list[Phrase] = []
    run: list[tuple[int, int]] = []

    def close() -> None:
        named = []
        for end in range(len(run), 0, -1):
            last = tokens[run[end - 1][1] - 1].text.lower()
            if lang != "kk" or last not in usage.bare:
                starts = range(max(0, end - 3), end)
                named.append(tuple(_name(tokens, run[i:end], _plain_rank(last, lang, usage, end - i), usage) for i in starts))
        if named:
            out.append(Phrase(run[0][0], run[-1][1], named[0], tuple(named[1:]), False))
        run.clear()

    for a, b in words:
        text = "".join(t.text for t in tokens[a:b]).lower()
        known = text in _BOUNDARIES or usage.common.get(text) in _BOUNDARIES
        if run and text.startswith("бол") and tokens[run[-1][0]].text.lower() == "пайда":  # not "profit" but "arose"
            run.pop()
            known = True
        if known or len(text) < 3 or not text[0].isalpha() or _KAZAKH_VERB_RE.fullmatch(text):
            close()
        else:
            run.append((a, b))
    close()
    return out
