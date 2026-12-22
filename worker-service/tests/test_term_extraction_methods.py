from types import SimpleNamespace

import pytest

from app.pipeline import term_extraction_methods as methods
from app.pipeline.noun_phrases import noun_phrases
from app.pipeline.term_extraction_methods import Term, TermIndex, nominative
from tests.tagged import tagged


def _index(*sentences, lang="en"):
    parsed = [tagged(s) for s in sentences]
    return TermIndex(parsed, [noun_phrases(tokens, lang) for tokens in parsed])


def test_spellings_of_a_term_are_counted_together():
    index = _index("fine/A~-~tuning/N helps/V", "fine/A tuning/N and robots/Np", "finetuning/N of a robot/N")

    assert index.resolve(("finetuning",)) == index.resolve(("fine", "tuning"))
    term = index.terms[index.resolve(("finetuning",))]
    assert len(term.mentions) == 3
    assert set(term.spellings) == {"fine-tuning", "fine tuning", "finetuning"}
    assert index.terms[("robot",)].label == "robot"


def test_mentions_point_at_the_text():
    sentence = "The neural/A networks/Np learn/V"
    index = _index(sentence)
    text = "The neural networks learn"

    (chunk, start, end), = index.terms[("neural", "network")].mentions
    assert (chunk, text[start:end]) == (0, "neural networks")


def test_abbreviation_stands_for_the_long_name():
    index = _index(
        "language/N models/Np ( LMs/Pp=lm ) are/X large/A",
        "LMs/Pp=lm and an LM/P=lm",
        "a language/N model/N",
    )

    assert index.resolve(("lm",)) == ("language", "model")
    assert ("lm",) not in index.terms
    assert index.terms[("language", "model")].label == "language model"
    assert index.wider(("language", "model")) == [("model",)]


def test_brackets_with_other_letters_are_not_an_abbreviation():
    index = _index("neural/A networks/Np ( USA/P )", "robots/Np ( mostly )")
    assert index.resolve(("usa",)) == ("usa",)


@pytest.mark.parametrize(
    ("forms", "key", "label"),
    [
        ({("robots", 0): 9, ("robot", 2): 1}, ("robot",), "robot"),
        ({("NASA", 2): 5}, ("nasa",), "NASA"),
        ({("Neural network", 2): 3, ("neural network", 2): 2}, ("neural", "network"), "neural network"),
        ({("neural networks", 0): 4}, ("neural", "network"), "neural network"),
        ({("politics", 0): 4}, ("politic",), "politics"),
        ({("SVMs", 0): 4}, ("svm",), "SVM"),
        ({("United States", 0): 4}, ("united", "state"), "United States"),
        # An abbreviation is shorter than the key and gives way to the full name.
        ({("LLM", 2): 50, ("large language model", 2): 3}, ("large", "language", "model"), "large language model"),
        # One misread form in a hundred does not decide.
        ({("data", 0): 200, ("datum", 2): 1}, ("datum",), "data"),
    ],
)
def test_label_is_the_dictionary_form(forms, key, label):
    term = Term(key, singular=True)
    term.forms.update(forms)
    assert term.label == label


def test_singular_is_not_invented():
    index = _index("paged/A optimizers/Np", "one optimizer/N", "sad/A blues/Np=blue", "mineral/N species/Np=specie")

    # "optimizer" is a word of these texts, "blue" and "specie" are mistakes of the lemmatizer.
    assert index.terms[("paged", "optimizer")].label == "paged optimizer"
    assert index.terms[("sad", "blue")].label == "sad blues"
    assert index.terms[("mineral", "specie")].label == "mineral species"


def _word(case, number, pos, base, gender=None):
    tag = SimpleNamespace(case=case, number=number, POS=pos, gender=gender)
    by_gender = base if isinstance(base, dict) else {}
    return SimpleNamespace(
        tag=tag, score=0.5, inflect=lambda grammemes: SimpleNamespace(word=next((by_gender[g] for g in grammemes if g in by_gender), base))
    )


def test_russian_label_is_put_into_the_nominative(monkeypatch):
    readings = {
        "нервной": [_word("gent", "sing", "ADJF", "нервная"), _word("ablt", "sing", "ADJF", "нервная")],
        "системы": [_word("nomn", "plur", "NOUN", "системы"), _word("gent", "sing", "NOUN", "система")],
        "ВИЧ-инфекции": [_word("gent", "sing", "NOUN", "вич-инфекция")],
        "человека": [_word("gent", "sing", "NOUN", "человек")],
        "без": [_word(None, None, "PREP", "без")],
        "пассажирского": [_word("gent", "sing", "ADJF", {"neut": "пассажирское", "masc": "пассажирский"}, "neut")],
        "транспорта": [_word("gent", "sing", "NOUN", "транспорт", "masc")],
    }
    monkeypatch.setattr(methods, "_russian_morphology", lambda: SimpleNamespace(parse=readings.__getitem__))

    assert nominative("нервной системы") == "нервная система"
    # Words after the head noun keep their form, letters keep their case.
    assert nominative("ВИЧ-инфекции человека") == "ВИЧ-инфекция человека"
    assert nominative("без") == "без"
    # The genitive of the adjective is the same in two genders, the noun decides.
    assert nominative("пассажирского транспорта") == "пассажирский транспорт"
    term = Term(("нервный", "система"))
    term.forms["нервной системы", 0] = 3
    assert term.label == "нервная система"


def test_russian_label_stays_as_written_without_the_morphology(monkeypatch):
    def missing():
        raise ImportError

    monkeypatch.setattr(methods, "_russian_morphology", missing)
    assert nominative("нервной системы") == "нервной системы"
