from types import SimpleNamespace

import pytest

from app.pipeline.taxonomy_build import text_relations
from app.pipeline.taxonomy_build.text_relations import head_terms, pattern_pairs, shorter_names
from tests.tagged import tagged


def _concept(label, *forms, lang="en"):
    return SimpleNamespace(canonical=label, surface_forms=list(forms), lang=lang)


def _chunk(text, chunk_id="c1", document_id="d1"):
    return SimpleNamespace(id=chunk_id, document_id=document_id, text=text)


def _pairs(found):
    return [(pair["hypernym"], pair["hyponym"]) for pair in found]


@pytest.fixture(autouse=True)
def _no_models(monkeypatch):
    monkeypatch.setattr(text_relations, "load_spacy", lambda lang: None)


def test_relation_is_stored_with_the_sentence_that_states_it():
    chunk = _chunk("Cars stop. Vehicles such as cars and trucks are heavy.\n\nVehicles such as")
    concepts = [_concept("vehicle", "Vehicles"), _concept("car", "cars"), _concept("truck", "trucks")]

    found = pattern_pairs({"en": [chunk]}, concepts)

    assert _pairs(found) == [("vehicle", "car"), ("vehicle", "truck")]
    assert found[0]["score"] == text_relations.RELIABILITY["such_as"]
    assert found[0]["evidence"] == {
        "method": "hearst",
        "pattern": "such_as",
        "confidence": text_relations.RELIABILITY["such_as"],
        "chunk_id": "c1",
        "snippet": "Vehicles such as cars and trucks are heavy.",
        "documents": 1,
    }


def test_documents_that_agree_make_a_relation_more_certain():
    text = "Vehicles such as cars."
    concepts = [_concept("vehicle", "vehicles"), _concept("car", "cars")]

    (twice,) = pattern_pairs({"en": [_chunk(text), _chunk(text, "c2", "d2")]}, concepts)
    (repeated,) = pattern_pairs({"en": [_chunk(text), _chunk(text, "c2", "d1")]}, concepts)

    once = text_relations.RELIABILITY["such_as"]
    assert twice["score"] == pytest.approx(1 - (1 - once) ** 2)
    assert (twice["evidence"]["documents"], twice["evidence"]["confidence"]) == (2, twice["score"])
    assert repeated["score"] == pytest.approx(once)


def test_strongest_wording_in_a_document_is_kept():
    texts = ["Cars, other vehicles and other vehicles.", "Cars and other vehicles.", "Vehicles like cars."]
    chunks = [_chunk(text, f"c{i}") for i, text in enumerate(texts)]

    (pair,) = pattern_pairs({"en": chunks}, [_concept("vehicle", "vehicles"), _concept("car", "cars")])

    assert (pair["evidence"]["pattern"], pair["evidence"]["chunk_id"]) == ("like", "c2")


def test_class_is_not_under_its_own_kind():
    concepts = [_concept("machine learning"), _concept("learning")]
    assert pattern_pairs({"en": [_chunk("Machine learning such as learning from examples.")]}, concepts) == []


def test_only_known_concepts_are_linked():
    assert pattern_pairs({"en": [_chunk("Vehicles such as cars.")]}, [_concept("vehicle", "vehicles")]) == []
    assert pattern_pairs({}, [_concept("vehicle")]) == []


def test_long_sentence_is_cut_around_the_relation():
    text = "it " * 200 + "vehicles such as cars " + "it " * 200
    (pair,) = pattern_pairs({"en": [_chunk(text)]}, [_concept("vehicle", "vehicles"), _concept("car", "cars")])

    snippet = pair["evidence"]["snippet"]
    assert "vehicles such as cars" in snippet
    assert len(snippet) <= text_relations.MAX_SNIPPET


def _heads(concepts):
    return {label: heads for label, heads in head_terms(concepts, shorter_names(concepts)).items() if heads}


def test_shorter_terms_with_the_same_head_the_longest_first():
    concepts = [_concept(label) for label in ("model", "language model", "large language model", "GPT-3", "robot")]

    assert shorter_names(concepts)["large language model"] == ["language model", "model"]
    assert _heads(concepts) == {"language model": ["model"], "large language model": ["language model", "model"]}


def test_other_spellings_of_the_head_are_recognised():
    assert _heads([_concept("television", "TV"), _concept("colour TV")]) == {"colour TV": ["television"]}
    assert _heads([_concept("TV", "television set"), _concept("television set")]) == {}  # a label means its own concept


def test_part_of_a_proper_name_is_not_its_class():
    concepts = [_concept("America"), _concept("North America"), _concept("ocean"), _concept("Atlantic Ocean")]
    assert _heads(concepts) == {"Atlantic Ocean": ["ocean"]}


def test_russian_head_is_the_first_noun(monkeypatch):
    sentences = {
        "обработка языка": "обработка/N:Nom языка/N:Gen=язык",
        "нервная система": "нервная/A:Nom система/N:Nom",
        "Древний Рим": "Древний/A:Nom Рим/P:Nom",
    }
    concepts = [_concept(label, lang="ru") for label in ("обработка", "язык", "система", "Рим", *sentences)]
    assert _heads(concepts) == {}  # no model, no guess

    monkeypatch.setattr(text_relations, "load_spacy", lambda lang: object())
    monkeypatch.setattr(
        text_relations, "parse", lambda labels, nlp: [tagged(sentences.get(label, f"{label}/N:Nom")) for label in labels]
    )

    assert _heads(concepts) == {"обработка языка": ["обработка"], "нервная система": ["система"]}
    assert shorter_names(concepts)["Древний Рим"] == ["Рим"]  # no class, but the lexicon knows what it is
