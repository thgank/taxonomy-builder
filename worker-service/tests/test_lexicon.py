import pytest

from app.pipeline import lexicon as module
from app.pipeline.lexicon import SUPERNATURAL, Usage, lemmatizer, load_lexicon
from tests.small_lexicon import CLASSES, sense, small_lexicon

LEXICON = small_lexicon()


def _classes(name, number=0):
    above, category = LEXICON.classes(sense(LEXICON, name, number))
    return [LEXICON.name(s) for s in above], category


def test_senses_are_weighted_by_their_use():
    found = LEXICON.senses(["cranes"], "en")

    assert {LEXICON.gloss[s]: weight for s, weight in found.items()} == {
        "a wading bird with long legs": 2.5**0.5,
        "a device that lifts heavy goods": 8.25**0.5,
    }
    assert LEXICON.senses(["unknown", "Dog"], "en") == {sense(LEXICON, "dog"): 40.5**0.5}
    assert LEXICON.senses(["unknown"], "en") == {}
    assert LEXICON.exact("cranes", "en") == {}


@pytest.mark.parametrize(
    ("text", "lang", "expected"),
    [
        ("Cats", "en", "cat"),
        ("motor-vehicles", "en", "motor vehicle"),
        ("motor  vehicle", "en", "motor vehicle"),
        ("glass", "en", None),
        ("МАШИНА", "ru", "машина"),
        ("иттер", "kk", "ит"),
        ("құстардың", "kk", "құс"),
        ("аю", "kk", "аю"),
        ("автомобилі", "kk", "автомобиль"),
        ("актерлер", "kk", "актер"),
        ("dog", "de", None),
    ],
)
def test_dictionary_form(text, lang, expected):
    assert LEXICON.dictionary_form([text], lang) == expected


class _Reading:
    def __init__(self, normal_form, pos):
        self.normal_form = normal_form
        self.tag = type("Tag", (), {"POS": pos})


class _Morphology:
    def parse(self, word):
        return {
            "машины": [_Reading("машинный", "ADJF"), _Reading("машина", "NOUN")],
            "рыбы": [_Reading("рыба", "NOUN"), _Reading("рыбы", "NOUN")],
        }.get(word, [])


def test_russian_endings_need_the_morphology(monkeypatch):
    monkeypatch.setattr(module, "russian_morphology", _Morphology)
    assert LEXICON.dictionary_form(["машины"], "ru") == "машина"

    def missing():
        raise ImportError

    monkeypatch.setattr(module, "russian_morphology", missing)
    assert LEXICON.dictionary_form(["машины"], "ru") is None


def test_russian_plural_keeps_the_senses_of_its_singular(monkeypatch):
    monkeypatch.setattr(module, "russian_morphology", _Morphology)
    fishes = "18 | Pisces | person | a person born in March | рыбы~2\n5 | fish~9 | vertebrate | an animal with gills | рыба"
    lexicon = small_lexicon(CLASSES + fishes)

    assert set(lexicon.senses(["рыбы"], "ru")) == {sense(lexicon, "Pisces"), sense(lexicon, "fish")}
    assert set(lexicon.senses(["рыба"], "ru")) == {sense(lexicon, "fish")}


def test_russian_words_are_known_in_kazakh_if_they_are_long_and_free():
    planet = sense(LEXICON, "planet")

    assert LEXICON.senses(["планета"], "kk")
    assert LEXICON.names["kk"][planet] == ["планета"]
    assert LEXICON.senses(["кран"], "kk") == {}
    assert LEXICON.is_word("планета") and not LEXICON.is_word("космос")


def test_only_the_usual_names_fit_a_class():
    assert LEXICON.names["ru"][sense(LEXICON, "vehicle")] == ["транспортное средство", "средство"]
    assert LEXICON.class_names["ru"][sense(LEXICON, "vehicle")] == ["транспортное средство"]
    assert LEXICON.class_names["en"][sense(LEXICON, "cat")] == ["cat"]


def test_classes_above_a_sense_stop_at_its_category():
    assert _classes("polar bear") == (["bear", "carnivore", "mammal", "vertebrate"], 5)
    assert _classes("truck") == (["motor vehicle", "vehicle", "instrumentality"], 6)
    assert _classes("animal") == ([], 5)
    assert _classes("player") == ([], 18)  # an actor is any person named by what they do
    assert _classes("angel") == ([], SUPERNATURAL)  # WordNet has gods and angels among people
    assert _classes("entity") == ([], 0)
    assert _classes("organism") == ([], 17)
    assert _classes("bacterium") == (["organism"], 17)  # not an animal, although WordNet keeps it in that file
    assert LEXICON.roots(5) == [sense(LEXICON, "animal")]


def test_misleading_classes_are_not_shown():
    assert not LEXICON.is_usable(sense(LEXICON, "instrumentality"))
    assert LEXICON.is_usable(sense(LEXICON, "vehicle"))


def test_closest_common_class_tells_how_related_two_senses_are():
    dog, cat, car = (sense(LEXICON, name) for name in ("dog", "cat", "car"))

    assert LEXICON.information(dog) == 1
    assert LEXICON.information(sense(LEXICON, "entity")) == pytest.approx(0, abs=0.01)
    assert LEXICON.shared_information(dog, cat) == LEXICON.information(sense(LEXICON, "carnivore"))
    assert LEXICON.shared_information(dog, cat) > LEXICON.shared_information(dog, car)


def test_proper_names_and_descriptions():
    paris = sense(LEXICON, "Paris")

    assert LEXICON.is_proper_name(paris, "Paris", "en")
    assert not LEXICON.is_proper_name(sense(LEXICON, "alpaca"), "Alpaca", "en")
    assert LEXICON.describe(paris, "en") == "Paris (city): the capital of France"
    assert LEXICON.describe(sense(LEXICON, "dog"), "ru") == "собака / dog (хищник / carnivore): an animal that barks"
    assert LEXICON.describe(sense(LEXICON, "entity"), "en") == "entity: everything that exists"


def test_usage_counts_words_and_phrases_with_any_ending():
    usage = Usage(["Motor vehicles are loud. A motor vehicle", "stops. Dogs, dog and Dog."], "en", LEXICON)

    assert (usage("dog"), usage("motor vehicle"), usage("cat"), usage("polar bear")) == (3, 2, 0, 0)
    assert usage("motor vehicle") == 2  # the second time from memory
    assert Usage(["бұл бұл"], "kk", LEXICON)("бұл") == 0  # a pronoun


def test_lexicon_in_the_repository():
    lexicon = load_lexicon()

    assert len(lexicon.file) > 80_000
    assert lemmatizer("en")("dogs") == "dog"
    for word, lang in (("cat", "en"), ("кошка", "ru"), ("мысық", "kk")):
        senses = lexicon.senses([word], lang)
        above, category = lexicon.classes(max(senses, key=senses.get))
        assert category == 5
        assert "mammal" in [lexicon.name(s) for s in above]
