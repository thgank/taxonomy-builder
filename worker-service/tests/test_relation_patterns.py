import pytest

from app.pipeline.noun_phrases import noun_phrases, parse, word_usage
from app.pipeline.relation_patterns import TRIGGER_RE, find_relations, linked_terms
from tests.tagged import tagged


def _relations(sentence, lang="en"):
    tokens = tagged(sentence)
    found = find_relations(tokens, noun_phrases(tokens, lang), lang)
    return [(r.parent.names[0].text, r.child.names[0].text, r.pattern) for r in found]


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        (
            "vehicles/Np such/A as cars/Np , trucks/Np and electric/A trains/Np",
            [("vehicles", "cars"), ("vehicles", "trucks"), ("vehicles", "electric trains")],
        ),
        ("sports/Np ( e.g. , tennis/N )", [("sports", "tennis")]),
        ("fuels/Np , including coal/N", [("fuels", "coal")]),
        ("metals/Np like iron/N", [("metals", "iron")]),
        ("cats/Np , dogs/Np and other animals/Np", [("animals", "cats"), ("animals", "dogs")]),
        ("Tennis/N is/X a popular/A type/N of sport/N", [("sport", "Tennis")]),
        ("Python/P is/X a language/N .", [("language", "Python")]),
        ("Renewable/A sources/Np include wind/N and sun/N", [("Renewable sources", "wind"), ("Renewable sources", "sun")]),
    ],
)
def test_english_patterns(sentence, expected):
    assert [pair[:2] for pair in _relations(sentence)] == expected


@pytest.mark.parametrize(
    "sentence",
    [
        "information/N including performance/N",  # a part of it, not a kind
        "tasks/Np including the instruction/N",  # one particular thing
        "companies/Np such/A as the owner/N of a shop/N",  # only a part of a longer phrase
        "anyone who travels/V into space/N , such/A as scientists/Np",  # nobody is a kind of space
        "models/Np with retrieval/N ( such/A as search/N )",  # can mean either
        "The size/N is/X a function/N of time/N",  # the class is only the beginning of a phrase
        "Beer/N is/X the world/N 's oldest/A drink/N",  # and so is a possessive
    ],
)
def test_wording_that_does_not_state_a_kind(sentence):
    assert _relations(sentence) == []


def test_list_belongs_to_the_plural_phrase_before_a_singular_one():
    assert _relations("users/Np of the information/N , such/A as investors/Np")[0][:2] == ("users", "investors")
    sentence = "models/Np that were/X not tuned/Vd on code/N , such/A as PaLM/P"
    assert _relations(sentence)[0][:2] == ("models", "PaLM")


def test_singular_class_with_an_article_is_not_replaced_by_a_plural_one():
    sentence = "processes/Np that need/V a hydrogen/N source/N like water/N"
    assert _relations(sentence) == [("hydrogen source", "water", "like")]


def test_next_class_is_not_a_member_of_the_list():
    found = _relations("traditions/Np such/A as festivals/Np , as well as activities/Np like games/Np")
    assert [pair[:2] for pair in found] == [("traditions", "festivals"), ("activities", "games")]


def test_comma_ends_an_opening_phrase():
    assert _relations("For games/Np such/A as chess/N , players/Np meet/V") == [("games", "chess", "such_as")]


def test_half_of_a_coordinated_phrase_is_not_a_member():
    found = _relations("companies/Np such/A as health/N and wellness/N clinics/Np")
    assert [pair[1] for pair in found] == ["wellness clinics"]


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        (
            "болезни/Np:Nom=болезнь , такие/A как корь/N:Nom и оспа/N:Nom",
            [("болезни", "корь"), ("болезни", "оспа")],
        ),
        ("такие/A=такой болезни/Np:Nom=болезнь , как корь/N:Nom", [("болезни", "корь")]),
        # "таких" agrees with the objects, not with the estimate.
        (
            "оценка/N:Nom блеска/N:Gen=блеск объектов/Np:Gen=объект , таких/A как кометы/Np:Nom=комета",
            [("объектов", "кометы")],
        ),
        ("животные/Np:Nom=животное , например , кошки/Np:Nom=кошка", [("животные", "кошки")]),
        ("вода/N:Nom и другие/A=другой вещества/Np:Nom=вещество", [("вещества", "вода")]),
        ("Теннис/N:Nom - вид/N:Nom спорта/N:Gen=спорт", [("спорта", "Теннис")]),
        ("Планета/N:Nom - небесное/A:Nom тело/N:Nom", [("небесное тело", "Планета")]),
        ("Ближайшей/A:Ins звездой/N:Ins=звезда является/V Солнце/P:Nom", [("Ближайшей звездой", "Солнце")]),
        ("в году/N:Loc=год ( например , комета/N:Nom )", []),
    ],
)
def test_russian_patterns(sentence, expected):
    assert [pair[:2] for pair in _relations(sentence, "ru")] == expected


def test_kazakh_class_is_the_first_plural_word_after_the_list():
    text = "Дәулеткерей, Қазанғап секілді саңлақ күйшілер дүйім жұртты"
    (tokens,) = parse([text], None)
    found = find_relations(tokens, noun_phrases(tokens, "kk", word_usage([tokens], "kk")), "kk")

    assert [(r.parent.names[0].text, r.child.names[0].text) for r in found] == [
        ("саңлақ күйшілер", "Дәулеткерей"),
        ("саңлақ күйшілер", "Қазанғап"),
    ]


def test_class_may_go_by_a_shorter_name_but_a_member_may_not():
    tokens = tagged("many European/A companies/Np=company such/A as banks/Np and large/A~-~scale/N farms/Np")
    terms = {("company",): "company", ("bank",): "bank", ("farm",): "farm"}

    found = linked_terms(tokens, noun_phrases(tokens, "en"), "en", lambda name: terms.get(name.key))

    assert [(parent, member) for parent, member, _ in found] == [("company", "bank")]


def test_term_is_not_its_own_class():
    tokens = tagged("banks/Np such/A as banks/Np")
    assert list(linked_terms(tokens, noun_phrases(tokens, "en"), "en", lambda name: name.key)) == []


@pytest.mark.parametrize(
    ("sentence", "triggers"),
    [
        ("Vehicles such as cars.", True),
        ("Tennis is a sport.", True),
        ("Two varieties of cheese.", True),
        ("Болезни, такие как корь.", True),
        ("The car stopped.", False),
        ("Поезд остановился.", False),
    ],
)
def test_trigger_regex_selects_sentences_worth_parsing(sentence, triggers):
    assert bool(TRIGGER_RE.search(sentence)) is triggers
