"""
One tree for all terms of a collection.

The lexicon says which classes a term belongs to, once word_senses has chosen its sense. Terms that the
lexicon does not know follow their head noun or what the texts say about them. Of the classes above the
terms only those are shown that the texts name and that make the tree easier to read.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import NamedTuple

from app.pipeline.lexicon import Lexicon
from app.pipeline.word_senses import Senses


class Category(NamedTuple):
    number: int  # see CATEGORY_ROOTS, 0 is the root of the tree


Node = str | int | Category  # a term (its label), a class (its sense in the lexicon) or a category
ROOT = Category(0)
CATEGORY_NAMES = {
    "en": {
        0: "entity", 4: "action or activity", 5: "animal", 6: "human-made object", 7: "quality or property",
        8: "part of an organism", 9: "knowledge or thought", 10: "information or communication", 11: "event", 12: "feeling",
        13: "food or drink", 14: "group or collection", 15: "place", 16: "motive", 17: "natural object",
        18: "person", 19: "phenomenon", 20: "plant", 21: "money or property", 22: "process",
        23: "quantity or measure", 24: "relation or part", 25: "shape", 26: "state or condition",
        27: "substance or material", 28: "time or period", 29: "supernatural being",
    },
    "ru": {
        0: "сущность", 4: "действие или деятельность", 5: "животное", 6: "созданный человеком предмет",
        7: "качество или свойство", 8: "часть организма", 9: "знание или мысль", 10: "информация или средство общения",
        11: "событие", 12: "чувство", 13: "еда или напиток", 14: "группа или совокупность", 15: "место", 16: "мотив",
        17: "природный объект", 18: "человек", 19: "явление", 20: "растение", 21: "деньги или имущество",
        22: "процесс", 23: "количество или мера", 24: "отношение или часть", 25: "форма", 26: "состояние или условие",
        27: "вещество или материал", 28: "время или период", 29: "сверхъестественное существо",
    },
    "kk": {
        0: "болмыс", 4: "әрекет немесе қызмет", 5: "жануар", 6: "адам жасаған зат", 7: "сапа немесе қасиет",
        8: "ағза бөлігі", 9: "білім немесе ой", 10: "ақпарат немесе қатынас құралы", 11: "оқиға", 12: "сезім",
        13: "тамақ немесе сусын", 14: "топ немесе жиынтық", 15: "орын", 16: "себеп", 17: "табиғи нысан", 18: "адам",
        19: "құбылыс", 20: "өсімдік", 21: "ақша немесе мүлік", 22: "үдеріс", 23: "мөлшер немесе өлшем",
        24: "қатынас немесе бөлік", 25: "пішін", 26: "күй немесе жағдай", 27: "зат немесе материал", 28: "уақыт немесе кезең",
        29: "табиғаттан тыс болмыс",
    },
}  # fmt: skip
# If a term of the texts has the name of a category in another sense, the category is put into the plural.
_PLURALS = {
    "animal": "animals", "part of an organism": "parts of organisms", "event": "events", "feeling": "feelings", "motive": "motives",
    "natural object": "natural objects", "person": "people", "phenomenon": "phenomena", "place": "places",
    "plant": "plants", "process": "processes", "shape": "shapes",
    "животное": "животные", "часть организма": "части организмов", "событие": "события", "чувство": "чувства", "место": "места",
    "мотив": "мотивы", "природный объект": "природные объекты", "человек": "люди", "явление": "явления",
    "растение": "растения", "процесс": "процессы", "форма": "формы",
    "жануар": "жануарлар", "ағза бөлігі": "ағза бөліктері", "оқиға": "оқиғалар", "сезім": "сезімдер",
    "орын": "орындар", "себеп": "себептер", "табиғи нысан": "табиғи нысандар", "адам": "адамдар",
    "құбылыс": "құбылыстар", "өсімдік": "өсімдіктер", "үдеріс": "үдерістер",
    "пішін": "пішіндер",
}  # fmt: skip

_PLACE, _NATURAL_OBJECT = 15, 17
SURE = 0.45  # a less likely sense is not trusted alone
AGREEMENT = 0.5  # share of the senses of an unsure term that must fall under a class
CATEGORY_AGREEMENT = 0.45
POSSIBLE = 0.1  # senses below this are ruled out
STATED = 0.75  # certainty of a relation in the texts that overrules the lexicon: two documents, or one of the best patterns
CLASS_PRICE = 0.45  # what an added class must save, in units of information (0..1) summed over its members


@dataclass(frozen=True)
class Term:
    label: str
    spellings: Sequence[str] = ()
    mentions: int = 1
    senses: Senses = field(default_factory=dict)  # the most likely first
    known: bool = False  # the senses are those of the term itself, not of its head noun
    heads: Sequence[str] = ()  # shorter terms with the same head noun, the longest first
    parents: Sequence[dict] = ()  # what the texts call it: pairs with evidence, the best first


@dataclass
class Tree:
    pairs: list[dict]
    classes: dict[str, str]  # label -> definition of the nodes that are not terms
    left_out: list[str]  # terms that no source could place


def grow_tree(
    terms: Iterable[Term], lexicon: Lexicon, usage: Callable[[str], int], lang: str = "en", max_depth: int = 0
) -> Tree:
    """`terms` go from the most to the least important, `usage` tells how often the texts use a word."""
    builder = _Builder({t.label: t for t in terms}, lexicon, usage, lang)
    builder.place_known_terms()
    builder.place_other_terms()
    builder.follow_heads()
    builder.follow_texts()
    builder.choose_classes()
    if max_depth:
        builder.cut(max_depth)
    return builder.tree()


class _Builder:
    def __init__(self, terms: dict[str, Term], lexicon: Lexicon, usage: Callable[[str], int], lang: str) -> None:
        self.terms = terms
        self.lexicon = lexicon
        self.usage = usage
        self.lang = lang
        self._class_name = lru_cache(maxsize=None)(self._class_name)
        self._class_node = lru_cache(maxsize=None)(self._class_node)
        self.parent: dict[Node, Node] = {}
        self.evidence: dict[Node, dict] = {}  # why the node is under its parent
        self.spelled = {lexicon.dictionary_form([t.label], lang): t.label for t in reversed(terms.values())}
        self.spelled |= {s.lower(): t.label for t in reversed(terms.values()) for s in (*t.spellings, t.label)}
        self.root: Node = self.spelled.get(CATEGORY_NAMES[lang][0], ROOT)
        self.members = self._count_members()
        self.sense = {t.label: self._settle_sense(t) for t in terms.values() if t.known}
        single = {label for label, sense in self.sense.items() if self._is_single(label, sense)}
        for label, term in terms.items():  # "Western Asia" is no kind of "Asia"
            heads = [head for head in term.heads if head not in single]
            self.terms[label] = replace(term, heads=heads, parents=[p for p in term.parents if p["hypernym"] not in single])
        self.term_of: dict[int, str] = {}  # class -> the most frequent term that can stand for it
        for label in sorted(self.sense, key=lambda name: -terms[name].mentions):
            sense = self.sense[label]
            if self._is_usual_name(terms[label], sense) or terms[label].senses[sense] >= SURE:
                self.term_of.setdefault(sense, label)
        self.categories: dict[int, Node] = {ROOT.number: self.root}  # a term may be a category itself: "animal"
        for number, name in CATEGORY_NAMES[lang].items():
            label = self.spelled.get(name, "")
            if self.sense.get(label) not in lexicon.roots(number):
                label = self._label(Category(number))
            if label in terms:
                self.categories.setdefault(number, label)
        for label in self.categories.values():
            self._put(label, self.root, {"method": "category"})

    # -- Senses and names -------------------------------------------------------------------------

    def _count_members(self) -> Counter:
        """How many terms fall under a class if every term has its most likely sense."""
        members: Counter = Counter()
        for term in self.terms.values():
            if term.senses:
                best = _best(term.senses)
                members.update(self.lexicon.classes(best)[0])
                head = self.terms.get(term.heads[0]) if term.heads and not term.known else None
                if head and best in head.senses and term.senses[best] >= AGREEMENT:
                    members[best] += 1  # "nuclear energy" speaks for the same sense of "energy"
        return members

    def _is_usual_name(self, term: Term, sense: int) -> bool:
        name = self.lexicon.dictionary_form((term.label, *term.spellings), self.lang)
        return any(usual.lower() == name for usual in self.lexicon.class_names[self.lang][sense])

    def _is_single(self, label: str, sense: int) -> bool:
        """Asia and Newton have no kinds. But "земля" in small letters is land more often than the Earth."""
        return sense in self.lexicon.single and label != label.lower()

    def _settle_sense(self, term: Term) -> int:
        """The most likely sense, or a less likely one that the term is a usual name of and many terms fall under."""

        def weight(sense: int) -> float:
            return term.senses[sense] * (1 + self.members[sense] * self._is_usual_name(term, sense))

        least = max(POSSIBLE, 0.25 * term.senses[_best(term.senses)])
        return max((s for s, share in term.senses.items() if share >= least), key=weight, default=_best(term.senses))

    def _class_name(self, sense: int) -> str | None:
        """The name that the texts use most."""
        return max(filter(self.usage, self.lexicon.class_names[self.lang][sense]), key=self.usage, default=None)

    def _label(self, node: Node) -> str:
        if isinstance(node, str):
            return node
        if isinstance(node, int):
            return self._class_name(node) or self.lexicon.name(node)
        name = CATEGORY_NAMES[self.lang][node.number]
        plural = _PLURALS.get(name, name)
        return plural if name in self.spelled and plural not in self.terms else name

    def _class_node(self, sense: int) -> Node | None:
        """The term with this meaning, or the class itself if it can be shown."""
        if not self.lexicon.is_usable(sense):
            return None
        if sense in self.term_of:
            return self.term_of[sense]
        name = self._class_name(sense)
        if name is None:
            return None
        term = self.terms.get(self.spelled.get(name.lower(), ""))
        if term is None:
            return sense
        return term.label if term.known and self._may_mean(term, (sense,)) and self._same_category(term, sense) else None

    def _may_mean(self, term: Term, senses: Iterable[int]) -> bool:
        return any(term.senses.get(sense, 0) >= POSSIBLE for sense in senses)

    def _same_category(self, term: Term, sense: int) -> bool:
        """Buildings do not go under "structure" if that term is a body part here."""
        return self.lexicon.classes(self.sense[term.label])[1] == self.lexicon.classes(sense)[1]

    def _category_node(self, number: int) -> Node:
        return self.categories.get(number, Category(number))

    # -- Placing ----------------------------------------------------------------------------------

    def _placed(self, node: Node) -> bool:
        return node in self.parent or node == self.root

    def _above(self, node: Node) -> list[Node]:
        out = []
        while node in self.parent:
            node = self.parent[node]
            out.append(node)
        return out

    def _put(self, node: Node, parent: Node, evidence: dict) -> bool:
        if self._placed(node) or node == parent or node in self._above(parent):
            return False
        self.parent[node], self.evidence[node] = parent, evidence
        if isinstance(parent, Category) and parent != self.root and parent not in self.parent:
            self.parent[parent], self.evidence[parent] = self.root, {"method": "category"}
        return True

    def _climb(self, node: Node, classes: Iterable[int], category: int, evidence: dict) -> bool:
        """Hang the node under the first class that can be shown, that class under the next one, and so on."""
        placed = False
        for above in [*map(self._class_node, classes), self._category_node(category)]:
            if node in self.parent:
                break
            if above is not None and self._put(node, above, evidence):
                placed = True
                node, sense = above, self.sense.get(above, above)
                evidence = {"method": "lexicon"}
                if isinstance(sense, int):
                    evidence["definition"] = self.lexicon.gloss[sense]
                if node in self.sense:
                    evidence["confidence"] = round(self.terms[node].senses[sense], 3)
        return placed

    def _place_by_sense(self, term: Term) -> bool:
        if not term.senses:
            return False
        sense = self.sense.get(term.label, _best(term.senses))
        classes, category = self.lexicon.classes(sense)
        share = term.senses[sense]
        evidence = {"method": "lexicon", "definition": self.lexicon.gloss[sense], "confidence": round(share, 3)}
        if not term.known:  # the sense is that of its head noun
            classes = (sense, *classes)
            if share >= SURE and self._is_single(term.label, sense):  # "Western Asia" is no continent, but a place
                return self._climb(term.label, (), _PLACE if category == _NATURAL_OBJECT else category, evidence)
        if share >= SURE or (term.known and self.members[sense]):
            return self._climb(term.label, classes, category, evidence)
        # Not sure about the sense: the lowest class that most senses share.
        under: Counter = Counter()
        for other, share in term.senses.items():
            found, top = self.lexicon.classes(other)
            under.update(dict.fromkeys(found, share) | {Category(top): share})
        evidence = {"method": "lexicon", "confidence": round(share, 3)}
        for i, above in enumerate(classes):
            if under[above] >= AGREEMENT:
                return self._climb(term.label, classes[i:], category, evidence | {"confidence": round(under[above], 3)})
        share = under[Category(category)]
        if share < CATEGORY_AGREEMENT:
            return False
        return self._climb(term.label, (), category, evidence | {"confidence": round(share, 3)})

    def place_known_terms(self) -> None:
        for label in self.sense:
            if not self._placed(label):
                self._place_by_sense(self.terms[label])

    def place_other_terms(self) -> None:
        """Shorter names first, they may be the classes of the longer ones."""
        waiting = sorted((t for t in self.terms.values() if not self._placed(t.label)), key=lambda t: len(t.label.split()))
        while waiting:
            rest = [term for term in waiting if not self._place_by_name_or_text(term)]
            if len(rest) == len(waiting):
                top = self._unknown_class(rest)
                if top is None:
                    break
                self._put(top, self.root, {"method": "category"})
            waiting = [term for term in rest if not self._placed(term.label)]

    def _unknown_class(self, terms: list[Term]) -> str | None:
        """Nobody knows what "renewable source" is, but it has members here: it starts a branch of its own."""

        def classes(term: Term) -> list[str]:
            return [c for c in (*term.heads, *(pair["hypernym"] for pair in self._told(term))) if not self._placed(c)]

        members = Counter(c for term in terms for c in dict.fromkeys(classes(term)))
        top = max(members, key=members.get, default=None)
        if top is None:
            return None
        below = {top}
        while above := next((c for c in classes(self.terms[top]) if c not in below), None):
            below.add(above)
            top = above
        return top

    def _place_by_name_or_text(self, term: Term) -> bool:
        head = next(filter(self._placed, term.heads), None)
        by_text = [
            lambda pair=pair: self._put(term.label, pair["hypernym"], pair["evidence"])
            for pair in self._told(term)
            if self._placed(pair["hypernym"])
        ]
        if head and not self._differs(term, head):
            by_name = [lambda: self._put(term.label, head, {"method": "lexical_specialization"})]
        else:
            by_name = [lambda: self._place_by_sense(term)]
        unsure = not head and term.senses and next(iter(term.senses.values())) < SURE
        text_first = term.label[:1].isupper() or unsure
        return any(place() for place in (by_text + by_name if text_first else by_name + by_text))

    def _told(self, term: Term) -> list[dict]:
        """Classes that the texts name, except those that the name of the term already shows."""
        return [
            pair
            for pair in term.parents
            if pair["hypernym"] not in term.heads
            and term.label not in self.terms[pair["hypernym"]].heads
        ]

    def _differs(self, term: Term, head: str) -> bool:
        """A "hot dog" is no animal: the head noun has another sense in the term than alone."""
        if not term.senses or head not in self.sense:
            return False
        category = self.lexicon.classes(self.sense[head])[1]
        same = sum(share for sense, share in term.senses.items() if self.lexicon.classes(sense)[1] == category)
        return same < POSSIBLE and not self._may_mean(self.terms[head], (_best(term.senses),))

    # -- Corrections ------------------------------------------------------------------------------

    def _move(self, node: Node, parent: Node, evidence: dict) -> None:
        self.parent[node], self.evidence[node] = parent, evidence

    def _can_move(self, node: Node, parent: Node) -> bool:
        placed = node in self.parent and parent in self.parent and node not in self.categories.values()
        return placed and node != parent and node not in self._above(parent)

    def follow_heads(self) -> None:
        """ "Polar bear" goes under "bear" if both are terms, whatever class the lexicon gives it."""
        for label, sense in self.sense.items():
            head = next(iter(self.terms[label].heads), None)
            if head in self.sense and self._can_move(label, head) and head not in self._above(label):
                term = self.terms[head]
                if self._same_category(term, sense) or self._may_mean(term, self.lexicon.classes(sense)[0]):
                    self._move(label, head, {"method": "lexical_specialization"})

    def follow_texts(self) -> None:
        """What the texts say replaces the class from the lexicon if it is a finer one."""
        for label in self.sense:
            for pair in self._told(self.terms[label]):
                finer = pair["hypernym"]
                if pair["score"] >= STATED and self._can_move(label, finer) and self.parent[label] != self.root:
                    if self.parent[label] in self._above(finer):
                        self._move(label, finer, pair["evidence"])
                        break

    # -- Shape ------------------------------------------------------------------------------------

    def _information(self, node: Node) -> float:
        if isinstance(node, Category) or node in self.categories.values():
            return 0.0
        sense = node if isinstance(node, int) else self.sense.get(node)
        return 1.0 if sense is None else self.lexicon.information(sense)

    def _remove(self, node: Node) -> None:
        """Its children go to its parent."""
        parent = self.parent.pop(node)
        for child, above in self.parent.items():
            if above == node:
                self.parent[child] = parent

    def choose_classes(self) -> None:
        """Show the set of classes with the lowest price.

        Every node costs the information that the class above it does not give; an added class costs
        CLASS_PRICE on top. The tree is small enough to find the exact optimum.
        """
        children = defaultdict(list)
        for node, parent in self.parent.items():
            children[parent].append(node)

        @lru_cache(maxsize=None)
        def price(node: Node, above: Node) -> tuple[float, bool]:
            gap = max(0.0, self._information(node) - self._information(above))
            shown = gap + sum(price(child, node)[0] for child in children[node])
            if not isinstance(node, int):
                return shown, True
            hidden = sum(price(child, above)[0] for child in children[node])
            return (shown + CLASS_PRICE, True) if shown + CLASS_PRICE < hidden else (hidden, False)

        stack = [(child, self.root) for child in children[self.root]]
        hidden = []
        while stack:
            node, above = stack.pop()
            is_shown = price(node, above)[1]
            if not is_shown:
                hidden.append(node)
            stack += [(child, node if is_shown else above) for child in children[node]]
        for node in hidden:
            self._remove(node)

        size = Counter(above for node in self.parent for above in self._above(node))
        taken = {self._label(node).lower() for node in (self.root, *self.parent) if not isinstance(node, int)}
        for node in sorted((n for n in self.parent if isinstance(n, int)), key=lambda n: (-size[n], n)):
            if self._label(node).lower() in taken:
                self._remove(node)
            taken.add(self._label(node).lower())
        self._drop_idle_classes()

    def _drop_idle_classes(self) -> None:
        """An added class has two members at least, a category one."""

        def idle() -> list[Node]:
            children = Counter(self.parent.values())
            least = {int: 2, Category: 1}
            return [node for node in self.parent if children[node] < least.get(type(node), 0)]

        while found := idle():
            for node in found:
                self._remove(node)

    def cut(self, max_depth: int) -> None:
        """A node that is too deep goes to its closest ancestor that may have children."""
        for node in sorted(self.parent, key=lambda n: len(self._above(n))):
            above = self._above(node)
            if len(above) > max_depth:
                self.evidence[node] = self.evidence[node] | {"through": self._label(above[0])}  # the evidence is about this class
                self.parent[node] = above[-max_depth]
        self._drop_idle_classes()

    def tree(self) -> Tree:
        pairs, classes = [], {}
        for node, parent in self.parent.items():
            evidence = self.evidence[node]
            pairs.append(
                {
                    "hypernym": self._label(parent),
                    "hyponym": self._label(node),
                    "score": _score(evidence),
                    "evidence": evidence,
                }
            )
            for shown in (node, parent):
                if not isinstance(shown, str):
                    classes[self._label(shown)] = self.lexicon.gloss[shown] if isinstance(shown, int) else ""
        return Tree(pairs, classes, [label for label in self.terms if not self._placed(label)])


def _best(senses: Senses) -> int:
    return next(iter(senses))


def _score(evidence: dict) -> float:
    """How often edges like this one are right in the checked collections; a debatable edge counts as half."""
    confidence = evidence.get("confidence")
    if confidence is None:  # by the head noun, or a class under its own class
        return 0.9
    return confidence if evidence["method"] == "hearst" else round(0.75 + 0.2 * confidence**4, 3)
