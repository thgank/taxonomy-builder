"""
Hearst patterns: "vehicles such as cars and trains" -> (vehicle, car), (vehicle, train).

Every noun phrase of a sentence is replaced by a numbered slot, so patterns see whole phrases and
never cut a term in half: "⟦0p⟧ such as ⟦1p⟧ and ⟦2p⟧" (p is plural, s is singular).
"""
from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from typing import NamedTuple, TypeVar

from app.pipeline.noun_phrases import KAZAKH_PLURAL_RE, Name, Phrase, Token
from app.pipeline.term_extraction_constants import RELATION_NOUNS

_SLOT_RE = re.compile(r"⟦(\d+)[sp]⟧")
_KIND = "(?:%s)" % "|".join(f"{n[:-1]}(?:y|ies)" if n[-1] == "y" else f"{n}(?:e?s)?" for n in sorted(RELATION_NOUNS))
T = TypeVar("T")


class Relation(NamedTuple):
    parent: Phrase
    child: Phrase
    pattern: str


def _patterns(det: str, joiner: str, templates: list[tuple[str, str]]) -> list[tuple[str, re.Pattern]]:
    """Fill the shorthands of a template.

    <H> class  <S> its only member  <L> list of members  <LEFT> list that ends before a conjunction
    <ONE> any phrase  <START> beginning of a sentence  <END> the class phrase is complete here
    """
    one = r"⟦\d+[sp]⟧"
    note = r"(?: \( [^()]{1,60} \))?"
    # A member followed by "of", "'s" or a verb form is only a part of a longer phrase or a clause, and one
    # followed by "such as" is the next class: "festivals, as well as activities like pub games".
    item = rf"(?:(?:{det}) )*{one}{note}(?! (?:of|['’]s|\w+ing|like|(?:, )?such as) )"
    parts = {
        "<H>": r"⟦(?P<h>\d+)[sp]⟧",
        "<S>": rf"(?:(?:a|an|the) )?(?P<l>{one}){note}",
        "<L>": rf"(?P<l>{item}(?: , {item})*(?: ,)? (?:{joiner}) {item}|{item}(?: , {item})+(?= ,? etc)|{item})",
        "<LEFT>": rf"(?P<l>{item}(?: [,/] {item})*)",
        "<ONE>": one,
        "<START>": rf"(?:^|(?<=[.!?;:] ))(?:\w+ {one} , )?",
        "<END>": r"(?! (?:of|['’]s|\w+ing) )(?! \( [^()]* \) ⟦)",
        "<NOTE>": note,
        "<KIND>": _KIND,
    }
    compiled = []
    for name, template in templates:
        for key, value in parts.items():
            template = template.replace(key, value)
        compiled.append((name, re.compile(template)))
    return compiled


_PATTERNS: dict[str, list[tuple[str, re.Pattern]]] = {
    "en": _patterns(
        r"the|a|an|its|their|his|her|our|your|this|these|those|some|many|most|any|all|other|certain|various|several"
        r"|both|either|two|three|four|five|early|modern|traditional|popular|common",
        r"and|or|and/or|as well as|&",
        [
            ("such_as", r"<H><NOTE>(?: ,| \()? such as <L>"),
            # Plural only: "information including performance" is a part of it, not a kind.
            ("including", r"⟦(?P<h>\d+)p⟧(?: ,| \()? (?:including|especially|particularly|notably|namely|(?:e\.g\.|eg|for example|for instance)(?: ,)?) <L>"),
            ("like", r"<H>(?: ,)? like <L>"),
            ("and_other", r"<LEFT>(?: ,)? (?:and|or) (?:(?:many|any|some|various|several|all) )?other (?:(?:such|similar|related|common) )?(?:<KIND> of )?<H><END>"),
            ("kind_of", r"<S>(?: ,)? (?:is|are|was|were) (?:\w+ly )?(?:(?:a|an|the|one|two|all|some|of|most|main|common|popular|specific|particular|special) )*<KIND> of (?:the |a |an )?<H><END>"),
            ("include", r"<START>(?:(?:the|some|other|common|main|popular|typical|major) )*⟦(?P<h>\d+)p⟧ include <L>"),
            ("is_a", r"<START><S> (?:is|was) (?:\w+ly )?(?:a|an|any|the|one of the) (?:\w+est )?<H><END>"),
        ],
    ),
    "ru": _patterns(
        r"эти|этот|эта|это|некоторые|многие|все|другие|различные|разные|самые|самый|самая",
        r"и|или|а также|либо|да",
        [
            ("such_as", r"<H><NOTE>(?: ,)? (?P<such>такие|таких|таким|такими)(?: ,)? как(?: ,)? <L>"),
            ("such_as", r"(?:такие|таких|таким|такими) (?:\w+ )?<H><NOTE>(?: ,)? как <L>"),
            ("including", r"<H>(?: ,| \()? (?:включая|особенно|в том числе|в частности|а именно|например)(?: ,)? <L>"),
            ("and_other", r"<LEFT>(?: ,)? (?:и|или) (?:(?:многие|многих|некоторые|некоторых|ряд) )?(?:други[ехм]|другими|друг(?:ой|ая|ое|ого|ую)|прочи[ехм]|прочими|ины[ехм]|иными) <H>"),
            ("kind_of", r"<S>(?: ,)? (?:- это|-|это|является|являются|был|была|было)(?: (?:один|одна|одно|одним|одной) из)?(?: \w+)? (?:вид\w*|разновидност\w+|тип\w*|форм\w+|раздел\w*|подраздел\w*|класс\w*|подкласс\w*|жанр\w*|отрасл\w+|пример\w*) <H>"),
            ("is_a", r"<START><S> (?:- это|-|это|является|являлся|являлась|относится к)(?: (?:один|одна|одно|одним|одной) из)? <H>"),
        ],
    ),
    "kk": _patterns(
        r"бұл|сол|барлық|кейбір|көптеген|түрлі",
        r"және|мен|бен|пен|немесе|не|әрі",
        [
            ("such_as", r"(?P<l>⟦\d+[sp]⟧(?: , ⟦\d+[sp]⟧)*(?: (?:және|мен|бен|пен|немесе) ⟦\d+[sp]⟧)?) (?:сияқты|секілді|тәрізді) <H>"),
            ("and_other", r"<LEFT>(?: ,)? (?:және|мен|бен|пен|немесе) (?:тағы )?басқа(?: да| де)? <H>"),
            ("including", r"<H>(?: ,)? (?:мысалы|соның ішінде|атап айтқанда)(?: ,)? <L>"),
            ("is_a", r"<START><S> - (?:бұл )?<H>(?: түр\w*)?(?: бірі)?(?: болып табылады)?(?= \.|$)"),
        ],
    ),
}
# Cheap test of a sentence before it is parsed.
TRIGGER_RE = re.compile(
    r"\b(?:such as|including|includes?|especially|particularly|notably|namely|e\.g|eg|for (?:example|instance)|like|other"
    rf"|(?:is|was) (?:\w+ly )?(?:an?|any|the|one)|{_KIND} of"
    r"|такие|таких|таким|такими|включая|особенно|том числе|частности|именно"
    r"|например|друг\w+|проч\w+|ины[ехм]|это|явля\w+|относится"
    r"|сияқты|секілді|тәрізді|басқа|мысалы|ішінде|айтқанда)\b|\s-\s",
    re.IGNORECASE,
)
_SUCH_CASES = {"такие": ("Nom", "Acc"), "таких": ("Gen", "Loc", "Acc"), "таким": ("Dat",), "такими": ("Ins",)}
_PREPOSITION = r"(?:of|in|into|for|with|to|on|from|by|about|between|within|outside|through)"
_WORD = r"(?: (?!⟦)[^\s,.;:]+)"
_AFTER_PREPOSITION_RE = re.compile(rf"(?:^| ){_PREPOSITION}{_WORD}{{0,2}} $")
_CLASS_OF_RE = re.compile(rf"⟦(\d+)p⟧(?: \( [^()]* \))?{_WORD}{{0,2}} {_PREPOSITION}{_WORD}{{0,2}} $")
_NOTE_RE = re.compile(r" \( [^()]* \)")
_FRONTED_RE = re.compile(
    r"^(?:in|for|with|unlike|among|like|on|at|by|from|under|within|across|besides|despite|as|для|в|на|среди|у|при) "
    r"(?:(?!⟦)[^\s,.;:]+ ){0,3}$"
)


def find_relations(tokens: list[Token], phrases: list[Phrase], lang: str) -> Iterator[Relation]:
    """Pairs in which `parent` names a class and `child` its member."""
    text, slots = _slot_text(tokens, phrases)
    for name, pattern in _PATTERNS.get(lang, ()):
        for match in pattern.finditer(text):
            sentence = re.split(r"(?<=[.!?;:]) ", text[: match.start("h") - 1])[-1]
            children = _members(tokens, slots, match, sentence, text)
            parent: Phrase | None = slots[int(match["h"])]
            if not children:
                continue
            if lang != "en":
                if name not in ("is_a", "kind_of"):
                    parent = _plural_part(tokens, parent, match)
                elif _case(tokens, parent) == "Nom" and _case(tokens, slots[children[0]]) == "Ins":
                    # "Ближайшей звездой является Солнце": the class comes first.
                    yield Relation(slots[children[0]], parent, name)
                    continue
            elif match.start("h") < match.start("l"):
                glue = text[match.start("h") : match.start("l")]
                parent = _attach(tokens, slots, int(match["h"]), children[0], sentence, glue)
            if parent is not None:
                yield from (Relation(parent, slots[child], name) for child in children if slots[child] is not parent)


def linked_terms(
    tokens: list[Token], phrases: list[Phrase], lang: str, find_term: Callable[[Name], T | None]
) -> Iterator[tuple[T, T, Relation]]:
    """(class, member, relation) for the relations whose both sides are terms.

    A class may go by a shorter name: "many European companies such as" is about companies. A member
    may not: "cars and other heavy vehicles" says nothing about vehicles in general.
    """
    for relation in find_relations(tokens, phrases, lang):
        member = find_term(relation.child.names[0])
        if member is None:
            continue
        for name in relation.parent.names:
            parent = find_term(name)
            if parent is not None:
                if parent != member:
                    yield parent, member, relation
                break


def _slot_text(tokens: list[Token], phrases: list[Phrase]) -> tuple[str, list[Phrase]]:
    words: list[str] = []
    slots: list[Phrase] = []
    at = {p.start: p for p in phrases}
    i = 0
    while i < len(tokens):
        phrase = at.get(i)
        if phrase is None:
            text = tokens[i].text
            words.append("." if "\n" in text else text.lower())
            i += 1
            continue
        head = phrase.names[-1]
        if head.end - phrase.start == 1 and tokens[phrase.start].lemma in RELATION_NOUNS:
            # "type of ...", "разновидность ...": keep the word, the class comes after it.
            words.append(tokens[phrase.start].text.lower())
            i += 1
            if phrase.inner:
                rest = phrase.inner[0]
                plural = tokens[rest[-1].end - 1].number == "Plur"
                at[i] = Phrase(rest[0].start, phrase.end, rest, phrase.inner[1:], plural)
            continue
        words.append(f"⟦{len(slots)}{'p' if phrase.plural else 's'}⟧")
        slots.append(phrase)
        i = phrase.end
    return " ".join(words), slots


def _case(tokens: list[Token], phrase: Phrase) -> str:
    return tokens[phrase.names[-1].end - 1].case


def _plural_part(tokens: list[Token], phrase: Phrase, match: re.Match) -> Phrase | None:
    """The part of a Russian or Kazakh phrase that names a class: the plural one next to the pattern's own words.

    "Оценка блеска туманных объектов, таких как кометы": a comet is an object, not an estimate.
    """
    such = match.groupdict().get("such")
    before = match[0].startswith(f"⟦{match['h']}")
    for names in sorted((phrase.names, *phrase.inner), key=lambda n: n[-1].end, reverse=before):
        head = tokens[names[-1].end - 1]
        plural = head.number == "Plur" if head.pos else KAZAKH_PLURAL_RE.fullmatch(head.text.lower())
        if plural and (such is None or head.case in _SUCH_CASES[such]):
            return phrase._replace(names=names)
    return None


def _attach(
    tokens: list[Token], slots: list[Phrase], parent: int, child: int, sentence: str, glue: str
) -> Phrase | None:
    """Find the class a list belongs to when the nearest phrase is singular.

    "users of the information, such as investors": investors are users, not information.
    """
    if slots[parent].plural:
        return slots[parent]
    article = tokens[slots[parent].start - 1].text.lower() if slots[parent].start else ""
    if article in ("a", "an") and not re.search(r" [,(] ", glue):
        return slots[parent]  # "processes that need a source like water"
    direct = _CLASS_OF_RE.search(sentence)
    if direct:
        return None if " ( " in glue else slots[int(direct[1])]  # "models with retrieval (e.g. Alpaca)" can mean either
    earlier = [int(k) for k in re.findall(r"⟦(\d+)p⟧", sentence)]
    if earlier:
        after = tokens[slots[earlier[-1]].end : slots[parent].start]
        if any(t.text.lower() in ("that", "which", "who") for t in after) or (after and after[0].participle):
            return slots[earlier[-1]]  # "models that were not tuned on code, namely PaLM"
    if slots[child].plural and _AFTER_PREPOSITION_RE.search(sentence):
        return None  # "anyone who travels into space, including scientists"
    return slots[parent]


def _members(tokens: list[Token], slots: list[Phrase], match: re.Match, sentence: str, text: str) -> list[int]:
    listed = _NOTE_RE.sub("", match["l"])  # brackets hold citations and abbreviations
    if match.start("h") < match.start("l") and " , " in listed and _FRONTED_RE.search(sentence):
        # "For games such as chess, players and organisers meet": the comma ends the opening phrase.
        if not text[match.end("l") :].startswith(" ,"):
            listed = listed[: listed.index(" , ")]
    members = [int(k) for k in _SLOT_RE.findall(listed)]
    return [
        member
        for member, following in zip(members, [*members[1:], None])
        if not _is_specific(tokens, slots[member])
        and (following is None or not _shares_head(tokens, slots[member], slots[following]))
    ]


def _is_specific(tokens: list[Token], phrase: Phrase) -> bool:
    """ "including the instructions", "a task that involves ...": one particular thing, not a kind."""
    determiner = tokens[phrase.start - 1].text.lower() if phrase.start else ""
    following = tokens[phrase.end].text.lower() if phrase.end < len(tokens) else ""
    if tokens[phrase.end - 1].pos == "PROPN":
        return False
    return determiner in ("the", "this", "these", "their", "its", "our", "your", "his", "her") or (
        determiner in ("a", "an") and following in ("that", "which", "who", "whose")
    )


def _shares_head(tokens: list[Token], left: Phrase, right: Phrase) -> bool:
    """ "health and wellness clinics": health is half of a phrase, not a member of the list."""
    between = [t.text.lower() for t in tokens[left.end : right.start]]
    return (
        between in (["and"], ["or"])
        and left.end - left.start == 1
        and not left.plural
        and len(right.names) > 1
        and tokens[right.start].pos == "NOUN"
    )
