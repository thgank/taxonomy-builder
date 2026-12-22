from types import SimpleNamespace

import pytest

from app.pipeline.noun_phrases import Usage, is_name_list, noun_phrases, parse, word_usage
from tests.tagged import tagged


def _names(sentence, lang="en", usage=Usage()):
    return [[name.text for name in phrase.names] for phrase in noun_phrases(tagged(sentence), lang, usage)]


def _plain(texts, lang):
    parsed = list(parse(texts, None))
    usage = word_usage(parsed, lang)
    return usage, [noun_phrases(tokens, lang, usage) for tokens in parsed]


def test_every_suffix_of_an_english_phrase_names_a_wider_class():
    (phrase,) = noun_phrases(tagged("The neural/A language/N models/Np work/V"), "en")

    assert [name.key for name in phrase.names] == [("neural", "language", "model"), ("language", "model"), ("model",)]
    assert phrase.names[0].text == "neural language models"
    assert phrase.plural is True
    assert {name.rank for name in phrase.names} == {0}
    assert noun_phrases(tagged("a robot/N"), "en")[0].names[0].rank == 2


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("various/A new/A robots/Np", [["robots"]]),
        ("many first/A~-~person/N shooters/Np", [["first-person shooters", "shooters"]]),
        ("models/Np trained/Vd on data/N", [["models"], ["data"]]),
        ("the trained/Vd models/Np", [["trained models", "models"]]),
        ("we have trained/Vd models/Np", [["trained models", "models"]]),
        ("they/N trained/Vd models/Np", [["they"], ["models"]]),
        ("as Smith/P et al. show/V", []),
        ("in 3d/N x/N 12/N", []),
        ("very deep/A", []),
    ],
)
def test_phrase_boundaries(sentence, expected):
    assert _names(sentence) == expected


def test_long_phrases_keep_the_last_words():
    assert _names("open/A domain/N question/N answering/N system/N")[0][0] == "domain question answering system"


def test_proper_names_do_not_lose_their_first_words():
    assert _names("North/P America/P") == [["North America"]]
    assert _names("the Atlantic/P Ocean/N") == [["Atlantic Ocean", "Ocean"]]
    usage = Usage(common={"organization": "organization"})
    assert _names("World/P Health/P Organization/P", usage=usage)[0][-1] == "Organization"
    # Plural names stay whole even if the word is a common noun elsewhere.
    assert _names("United/P Nations/Pp", usage=Usage(common={"nations": "nation"})) == [["United Nations"]]


def test_word_usage_settles_what_the_tagger_decides_differently():
    parsed = [
        tagged("machine/N learning/N models/Np"),
        tagged("machine/N learning/N"),
        tagged("machine/N learning/V"),
        tagged("Windows/P runs/V , windows/Np=window break/V , Windows/P"),
    ]
    usage = word_usage(parsed, "en")

    assert ("machine", "learning") in usage.gerunds
    assert usage.common["models"] == "model"
    assert "windows" in usage.names
    assert _names("machine/N learning/V", usage=usage) == [["machine learning", "learning"]]
    # A heading is read as a proper name but means the same models.
    (heading,) = noun_phrases(tagged("Language/P Models/Pp=models"), "en", usage)
    assert heading.names[0].key == ("language", "model")
    assert heading.plural is True and heading.names[0].rank == 0
    assert noun_phrases(tagged("LLMs/P"), "en")[0].names[0].key == ("llm",)


def test_weak_modifier_stays_in_a_fixed_name():
    parsed = [tagged("a large/A language/N model/N")] * 5 + [tagged("a language/N model/N of large/A size/N")] * 20
    usage = word_usage(parsed, "en")

    assert usage.fixed == {("large", "language", "model")}
    assert _names("large/A language/N models/Np", usage=usage)[0][0] == "large language models"
    assert _names("large/A models/Np", usage=usage) == [["models"]]
    # One use in ten is a description, not a name.
    assert not word_usage(parsed + [tagged("language/N model/N")] * 25, "en").fixed


def test_russian_head_comes_first_and_may_take_a_genitive():
    sentence = "обработка/N:Nom естественного/A:Gen=естественный языка/N:Gen=язык"
    (phrase,) = noun_phrases(tagged(sentence), "ru")

    assert [name.key for name in phrase.names] == [("обработка", "естественный", "язык"), ("обработка",)]
    assert [[name.text for name in names] for names in phrase.inner] == [["естественного языка", "языка"]]
    assert phrase.names[0].rank == 2
    assert noun_phrases(tagged("нервные/A:Nom системы/Np:Nom=система"), "ru")[0].names[0].rank == 1
    assert noun_phrases(tagged("нервной/A:Gen системы/N:Gen=система"), "ru")[0].names[0].rank == 0


def test_text_without_a_model_is_cut_at_stopwords_and_triggers():
    _, (found,) = _plain(["Renewable sources including solar energy are growing."], "en")

    assert [phrase.names[0].text for phrase in found] == ["Renewable sources", "solar energy", "growing"]
    # Any word may be the head, so shorter runs are candidates too.
    assert [[name.text for name in names] for names in found[1].inner] == [["solar"]]


def test_untagged_words_share_the_key_of_their_shortest_form():
    usage, ((first,), (second,)) = _plain(["neural networks", "network"], "en")

    assert usage.common["networks"] == "network"
    assert first.names[-1].key == second.names[-1].key == ("network",)
    assert first.names[-1].rank < second.names[-1].rank
    assert word_usage(parse(["networks", "network"], None), "en", fuzz_threshold=100).common["networks"] == "networks"


def test_kazakh_endings_verbs_and_adjectives():
    texts = ["Күн жүйесінің көрінген жүйе", "химиялық жүйесі"] + ["химиялық"] * 4
    usage, found = _plain(texts, "kk")

    assert usage.common["жүйесінің"] == usage.common["жүйесі"] == "жүйе"
    # "көрінген" is a verb form and ends the phrase; "химиялық" never takes an ending, so it is not a noun.
    assert [phrase.names[0].key for phrase in found[0]] == [("күн", "жүйе"), ("жүйе",)]
    assert usage.bare == {"химиялық"}
    assert [[name.text for name in names] for names in (found[1][0].names, *found[1][0].inner)] == [
        ["химиялық жүйесі", "жүйесі"]
    ]
    assert found[2] == []


def test_kazakh_verb_to_arise_is_not_a_profit():
    _, found = _plain(["Аурудан пайда болады.", "Жаңа тау пайда болу", "Кәсіпорын пайдасы"], "kk")

    words = [name.text for phrases in found for phrase in phrases for names in (phrase.names, *phrase.inner) for name in names]
    assert "пайда" not in words and "болу" not in words
    assert {"Аурудан", "тау", "пайдасы"} <= set(words)


def test_author_lists_are_recognised():
    assert is_name_list(tagged("John/P Smith/P , Mary/P Jones/P , University/P of Oslo/P"))
    assert not is_name_list(tagged("Smith/P builds/V robots/Np"))


def test_parse_reads_spacy_documents():
    def token(text, pos, idx, **morph):
        features = {key: [value] for key, value in morph.items()}
        return SimpleNamespace(
            text=text, lemma_=text, pos_=pos, idx=idx, whitespace_=" ", morph=SimpleNamespace(get=lambda k: features.get(k, []))
        )

    docs = [[token("Trained", "VERB", 0, VerbForm="Part", Tense="Past"), token("models", "NOUN", 8, Number="Plur", Case="Nom")]]
    nlp = SimpleNamespace(pipe=lambda texts, batch_size: iter(docs))

    (tokens,) = parse(["Trained models"], nlp)

    assert tokens[0].participle is True and tokens[0].lemma == "trained"
    assert (tokens[1].number, tokens[1].case, tokens[1].start, tokens[1].space) == ("Plur", "Nom", 8, True)


def test_english_gerund_ends_a_phrase_in_a_russian_text():
    usage = Usage(gerunds=frozenset({("deep", "learning")}))

    assert _names("deep/A learning/V", "ru", usage) == [["deep learning", "learning"]]
    (phrase,) = noun_phrases(tagged("модель/N:Nom deep/A learning/V"), "ru", usage)
    assert [names[0].text for names in (phrase.names, *phrase.inner)] == ["модель", "deep learning"]
