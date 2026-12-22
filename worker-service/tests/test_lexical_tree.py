from collections import Counter, defaultdict
from dataclasses import replace

import pytest

from app.pipeline.lexicon import CATEGORY_ROOTS, SUPERNATURAL
from app.pipeline.taxonomy_build.lexical_tree import CATEGORY_NAMES, Term, grow_tree
from tests.small_lexicon import sense, small_lexicon

LEXICON = small_lexicon()


def _term(label, *, senses=None, known=True, lang="en", **other):
    if senses is None:
        found = LEXICON.senses([label], lang) if known else {}
        senses = {s: weight / sum(found.values()) for s, weight in sorted(found.items(), key=lambda f: -f[1])}
    return Term(label, senses=senses, known=known, **other)


def _told(parent, child, score=0.8, documents=1):
    return {
        "hypernym": parent,
        "hyponym": child,
        "score": score,
        "evidence": {"method": "hearst", "confidence": score, "documents": documents},
    }


def _tree(terms, words="", lang="en", **settings):
    """`words`: which class names the texts use."""
    used = Counter(name.strip() for name in words.split(","))
    return grow_tree(terms, LEXICON, lambda name: used[name.lower()], lang, **settings)


def _edges(tree):
    return {(pair["hypernym"], pair["hyponym"]) for pair in tree.pairs}


def _above(tree, label):
    parent = {pair["hyponym"]: pair["hypernym"] for pair in tree.pairs}
    assert len(parent) == len(tree.pairs), "two parents"
    out = []
    while label in parent:
        label = parent[label]
        assert label not in out, "cycle"
        out.append(label)
    return out


def test_classes_that_the_texts_name_are_added_if_they_join_terms():
    terms = [_term("cat"), _term("dog"), _term("bird"), _term("truck")]

    tree = _tree(terms, "carnivore, mammal, vehicle")

    assert _edges(tree) == {
        ("entity", "animal"),
        ("animal", "carnivore"),
        ("carnivore", "cat"),
        ("carnivore", "dog"),
        ("animal", "bird"),
        ("entity", "human-made object"),
        ("human-made object", "truck"),
    }
    assert tree.classes == {"entity": "", "animal": "", "human-made object": "", "carnivore": "a mammal that eats meat"}
    assert tree.left_out == []


def test_a_term_is_the_class_of_other_terms():
    tree = _tree([_term("cat"), _term("mammal"), _term("animal"), _term("polar bear"), _term("bear")])

    assert _above(tree, "polar bear") == ["bear", "mammal", "animal", "entity"]
    assert _above(tree, "cat") == ["mammal", "animal", "entity"]
    assert set(tree.classes) == {"entity"}


def test_every_edge_says_where_it_comes_from():
    tree = _tree([_term("cat"), _term("old cat", known=False, heads=["cat"])])
    pairs = {pair["hyponym"]: pair for pair in tree.pairs}

    assert pairs["cat"]["evidence"] == {"method": "lexicon", "definition": "an animal that purrs", "confidence": 1.0}
    assert pairs["cat"]["score"] == 0.95
    assert pairs["old cat"]["evidence"] == {"method": "lexical_specialization"}
    assert pairs["animal"]["evidence"] == {"method": "category"}


def test_evidence_of_a_term_does_not_depend_on_the_order_of_the_terms():
    """The second term may already hang there as the class of the first one."""
    terms = [_term("mammal", senses={sense(LEXICON, "mammal"): 0.6, sense(LEXICON, "city"): 0.4}), _term("cat")]

    first, second = ({pair["hyponym"]: pair for pair in _tree(order).pairs} for order in (terms, terms[::-1]))

    assert first["mammal"] == second["mammal"]
    assert second["mammal"]["evidence"] == {"method": "lexicon", "definition": "an animal that feeds milk", "confidence": 0.6}
    assert second["mammal"]["score"] == 0.776 < second["cat"]["score"]


def test_unsure_term_goes_under_what_its_senses_share():
    dog, cat, crane, city = (sense(LEXICON, name) for name in ("dog", "cat", "crane", "city"))
    terms = [
        _term("mammal"),
        _term("pet", senses={dog: 0.4, cat: 0.35, city: 0.25}),
        _term("beast", senses={dog: 0.3, crane: 0.3, city: 0.4}),
        _term("thing", senses={dog: 0.3, city: 0.35, sense(LEXICON, "car"): 0.35}),
        _term("friend", senses={dog: 0.3, city: 0.28, sense(LEXICON, "car"): 0.25, crane: 0.17}),
    ]

    tree = _tree(terms)

    assert _above(tree, "pet") == ["mammal", "animal", "entity"]
    assert _above(tree, "friend") == ["animal", "entity"]  # some animal
    assert tree.left_out == ["beast", "thing"]


def test_less_likely_sense_is_taken_if_it_is_the_class_of_other_terms():
    bird, device = sense(LEXICON, "crane", 0), sense(LEXICON, "crane", 1)
    terms = [_term("crane", senses={device: 0.6, bird: 0.4})]
    assert _above(_tree(terms), "crane")[0] == "human-made object"

    lexicon = small_lexicon(
        """
        3 | entity || everything
        3 | animal | entity | a living being
        3 | artifact | entity | a man-made thing
        5 | jaguar | animal | a big cat
        5 | black jaguar | jaguar | a dark jaguar
        5 | young jaguar | jaguar | a small jaguar
        6 | jaguar#2 | artifact | a car
        """
    )
    senses = {sense(lexicon, "jaguar", 1): 0.6, sense(lexicon, "jaguar", 0): 0.4}
    members = [Term(f"{kind} jaguar", senses={sense(lexicon, f"{kind} jaguar"): 1.0}, known=True) for kind in ("black", "young")]
    tree = grow_tree([Term("jaguar", senses=senses, known=True), *members], lexicon, lambda name: 0)
    assert _above(tree, "black jaguar") == ["jaguar", "animal", "entity"]


def test_longer_names_tell_the_sense_of_a_term():
    bird, device = sense(LEXICON, "crane", 0), sense(LEXICON, "crane", 1)
    longer = _term("white crane", senses={bird: 0.9, device: 0.1}, known=False, heads=["crane"])

    tree = _tree([_term("crane", senses={device: 0.6, bird: 0.4}), longer])

    assert _above(tree, "white crane") == ["crane", "animal", "entity"]


def test_rare_name_of_a_class_does_not_stand_for_it():
    unsure = {sense(LEXICON, "city"): 0.4, sense(LEXICON, "planet"): 0.35}

    rare = _tree([_term("градус", senses=unsure, lang="ru"), _term("Париж", lang="ru")], lang="ru")
    usual = _tree([_term("город", senses=unsure, lang="ru"), _term("Париж", lang="ru")], lang="ru")

    assert "градус" not in _above(rare, "Париж")
    assert _above(usual, "Париж")[0] == "город"


def test_term_with_another_meaning_does_not_stand_for_the_class():
    """In these texts a "vehicle" is a means to an end, now and then a car."""
    goal, vehicle = sense(LEXICON, "mission"), sense(LEXICON, "vehicle")

    tree = _tree([_term("vehicle", senses={goal: 0.8, vehicle: 0.2}), _term("car"), _term("truck")], "vehicle")

    assert _above(tree, "vehicle") == ["knowledge or thought", "entity"]
    assert _above(tree, "car") == _above(tree, "truck") == ["human-made object", "entity"]


def test_other_name_of_a_category_is_a_member_of_it():
    tree = _tree([_term("creature"), _term("cat"), _term("artifact"), _term("truck")])

    assert _above(tree, "creature") == _above(tree, "cat") == ["animal", "entity"]
    assert _above(tree, "artifact") == _above(tree, "truck") == ["human-made object", "entity"]


def test_term_with_the_name_and_the_meaning_of_a_category_is_the_category():
    assert _above(_tree([_term("animals"), _term("cat")]), "cat") == ["animals", "entity"]


def test_unknown_term_follows_its_head_noun_or_the_texts():
    terms = [
        _term("car"),
        _term("race car", known=False, heads=["car"]),
        _term("Model T", known=False, parents=[_told("car", "Model T")]),
        _term("hybrid", known=False, parents=[_told("unheard", "hybrid"), _told("race car", "hybrid")]),
        _term("unheard", known=False),
    ]

    tree = _tree(terms)

    assert _above(tree, "race car") == ["car", "human-made object", "entity"]
    assert _above(tree, "Model T")[0] == "car"
    assert _above(tree, "hybrid")[0] == "race car"
    assert tree.left_out == ["unheard"]


def test_name_counts_more_than_the_texts_unless_it_is_a_proper_one():
    terms = [_term("dog"), _term("truck")]
    for label in ("big dog", "Big Dog"):
        terms.append(_term(label, known=False, heads=["dog"], parents=[_told("truck", label)]))

    tree = _tree(terms)

    assert (_above(tree, "big dog")[0], _above(tree, "Big Dog")[0]) == ("dog", "truck")


def test_class_named_by_the_texts_may_wait_for_its_own_class():
    terms = [
        _term("car"),
        _term("a", known=False, parents=[_told("b", "a")]),
        _term("b", known=False, parents=[_told("c", "b")]),
        _term("c", known=False, parents=[_told("car", "c")]),
    ]

    assert _above(_tree(terms), "a") == ["b", "c", "car", "human-made object", "entity"]


def test_unknown_class_with_members_starts_its_own_branch():
    terms = [
        _term("solar panel", known=False, parents=[_told("renewable source", "solar panel")]),
        _term("renewable source", known=False),
        _term("old solar panel", known=False, heads=["solar panel"]),
        _term("x", known=False, parents=[_told("y", "x")]),
        _term("y", known=False, parents=[_told("x", "y")]),  # the texts contradict themselves
        _term("nobody", known=False),
    ]

    tree = _tree(terms)

    assert _above(tree, "old solar panel") == ["solar panel", "renewable source", "entity"]
    assert sorted(len(_above(tree, label)) for label in "xy") == [1, 2]
    assert tree.left_out == ["nobody"]


def test_head_noun_in_another_sense_is_no_class():
    hot_dog = sense(LEXICON, "hot dog")
    terms = [_term("dog"), _term("spicy hot dog", senses={hot_dog: 0.95}, known=False, heads=["dog"])]

    assert _above(_tree(terms), "spicy hot dog") == ["food or drink", "entity"]

    unsure = {hot_dog: 0.5, sense(LEXICON, "sport"): 0.45, sense(LEXICON, "dog"): 0.05}
    assert _above(_tree([terms[0], replace(terms[1], senses=unsure)]), "spicy hot dog") == ["food or drink", "entity"]


def test_known_term_goes_under_its_head_noun():
    terms = [_term("bear"), _term("polar bear", heads=["bear"]), _term("hot dog", heads=["dog"]), _term("dog")]

    tree = _tree(terms)

    assert _above(tree, "polar bear")[0] == "bear"
    assert _above(tree, "hot dog") == ["food or drink", "entity"]  # another category

    both = {sense(LEXICON, "player"): 0.8, sense(LEXICON, "bear"): 0.2}  # the texts also use "bear" for the animal
    assert _above(_tree([_term("bear", senses=both), terms[1]]), "polar bear")[0] == "bear"


def test_single_thing_has_no_kinds():
    """ "Old Paris" is a place, but not a kind of "Paris" as an "old city" is a kind of "city"."""
    paris = _term("Paris")
    terms = [
        paris,
        _term("Old Paris", senses=paris.senses, known=False, heads=["Paris"]),
        _term("Latin Quarter", known=False, parents=[_told("Paris", "Latin Quarter")]),
        _term("Western Asia", senses=_term("Asia").senses, known=False),  # a part of a natural object
    ]

    tree = _tree(terms, "city")

    assert _above(tree, "Old Paris") == _above(tree, "Western Asia") == ["place", "entity"]
    assert tree.left_out == ["Latin Quarter"]

    land = [_term("asia", senses=_term("Asia").senses), _term("arable asia", known=False, heads=["asia"])]
    assert _above(_tree(land), "arable asia")[0] == "asia"  # as "arable earth" is a kind of "earth"


def test_texts_may_name_a_finer_class_than_the_lexicon():
    predator = _term("predator", known=False, parents=[_told("animal", "predator")])
    animal, dog = _term("animal"), _term("dog", parents=[_told("predator", "dog", 0.9)])
    rumour = _term("dog", parents=[_told("predator", "dog", 0.65)])

    assert _above(_tree([animal, dog, predator]), "dog") == ["predator", "animal", "entity"]
    assert _above(_tree([animal, rumour, predator]), "dog") == ["animal", "entity"]


def test_deep_branches_are_folded():
    labels = ["animal", "vertebrate", "mammal", "carnivore", "bear", "polar bear"]
    full, cut = (_tree([_term(label) for label in labels], max_depth=depth) for depth in (0, 3))

    assert len(_above(full, "polar bear")) == 6
    through = {pair["hyponym"]: pair["evidence"].get("through") for pair in cut.pairs}  # the class that the evidence is about
    assert (through["mammal"], through["polar bear"]) == (None, "bear")
    assert _above(cut, "polar bear") == ["vertebrate", "animal", "entity"]
    assert max(len(_above(cut, label)) for label in labels) == 3


def test_class_that_says_little_is_not_shown():
    assert _above(_tree([_term("cat"), _term("bird")], "vertebrate"), "cat") == ["animal", "entity"]
    assert _above(_tree([_term("cat"), _term("bird"), _term("bear")], "vertebrate"), "cat")[0] == "vertebrate"


def test_two_classes_with_one_name_do_not_become_one():
    lexicon = small_lexicon(
        """
        3 | entity || everything
        3 | animal | entity | a living being
        3 | artifact | entity | a man-made thing
        5 | jaguar | animal | a big cat | ягуар
        5 | leo | jaguar | a jaguar
        5 | rex | jaguar | a jaguar
        5 | max | jaguar | a jaguar
        6 | sports car | artifact | a fast car | ягуар
        6 | mark one | sports car | a car
        6 | mark two | sports car | a car
        """
    )
    labels = ["leo", "rex", "max", "mark one", "mark two"]
    terms = [Term(label, senses={sense(lexicon, label): 1.0}, known=True) for label in labels]

    tree = grow_tree(terms, lexicon, {"ягуар": 5}.get, "ru")

    assert _above(tree, "leo") == ["ягуар", "животное", "сущность"]
    assert _above(tree, "mark one") == ["созданный человеком предмет", "сущность"]


def test_names_do_not_clash():
    terms = [
        _term("person", senses={sense(LEXICON, "city"): 1.0}),  # so the category is called "people"
        _term("player"),
        _term("places", senses={sense(LEXICON, "player"): 1.0}),  # so the category is called "place"
        _term("entity", known=False),
    ]

    tree = _tree(terms)

    assert _above(tree, "player") == ["people", "entity"]
    assert _above(tree, "places") == ["people", "entity"]
    assert _above(tree, "person") == ["place", "entity"]
    assert "entity" not in tree.left_out


def test_term_becomes_the_category_if_no_other_name_is_left():
    terms = [_term("place", senses={sense(LEXICON, "dog"): 1.0}), _term("places", senses={sense(LEXICON, "cat"): 1.0})]

    tree = _tree([*terms, _term("city")])

    assert _above(tree, "city") == ["place", "entity"]


@pytest.mark.parametrize(("lang", "cat", "animal"), [("ru", "кошка", "животное"), ("kk", "мысық", "жануар")])
def test_classes_have_names_in_the_language_of_the_texts(lang, cat, animal):
    tree = _tree([_term(cat, lang=lang)], lang=lang)

    assert _above(tree, cat) == [animal, CATEGORY_NAMES[lang][0]]


def test_every_category_has_a_name_in_every_language():
    en, ru, kk = (CATEGORY_NAMES[lang] for lang in ("en", "ru", "kk"))

    assert set(en) == set(ru) == set(kk) == {0, *CATEGORY_ROOTS, SUPERNATURAL}
    assert not set(ru.values()) & set(kk.values())  # a Russian name was among the Kazakh ones


def test_tree_is_a_tree_whatever_the_terms_are():
    words = [name for names in LEXICON.names["en"] for name in names[:1]]
    for seed in range(60):
        picked = [words[(seed * 7 + i * (seed + 3)) % len(words)] for i in range(12)]
        terms = {word: _term(word) for word in picked}
        for i, word in enumerate(picked):
            name = f"new {word}"
            told = [_told(f"new {picked[(i + seed) % 12]}", name), _told(picked[i - 1], name)]
            terms[name] = _term(name, known=False, heads=[word] if (i + seed) % 3 else [], parents=told)
        depth = 2 + seed % 4

        tree = _tree(terms.values(), ", ".join(words[seed % 5 :: 3]), max_depth=depth)

        nodes = {label for edge in _edges(tree) for label in edge}
        chains = {label: _above(tree, label) for label in nodes}
        assert {chain[-1] for chain in chains.values() if chain} == {"entity"}
        assert max(map(len, chains.values())) <= depth
        assert set(terms) - {"entity"} == (nodes | set(tree.left_out)) & (set(terms) - {"entity"})
        assert not nodes & set(tree.left_out)
        children = defaultdict(set)
        for parent, child in _edges(tree):
            children[parent].add(child)
        assert not [label for label in nodes - set(terms) if label != "entity" and not children[label]]
