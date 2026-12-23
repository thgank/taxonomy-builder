"""Terms, build and evaluation one after another on a small collection: rows are kept in memory, there are no models."""
from __future__ import annotations

import json
import uuid

import httpx
import pytest

from app.db import (
    Concept,
    ConceptOccurrence,
    Document,
    DocumentChunk,
    Job,
    JobEvent,
    TaxonomyEdge,
    TaxonomyVersion,
)
from app.pipeline import evaluation, lexicon, taxonomy_builder, term_extraction
from app.pipeline.taxonomy_build import build_generation, text_relations
from tests.small_lexicon import CLASSES, sense, small_lexicon, word_vectors

DOCUMENTS = [
    [
        "Vehicles such as electric cars, cargo trucks and motorcycles are heavy.",
        "Electric cars are quiet. Cargo trucks are not. Motorcycles are fast.",
        "The solar panels and the wind turbines feed the power grid.",
    ],
    [
        "Renewable sources such as solar panels and wind turbines are cheap.",
        "Electric cars and cargo trucks use the power grid. The power grid is old.",
        "Sports such as tennis and football are popular.",
    ],
    [
        "Tennis, football and other sports are popular. Football is played with the ball.",
        "Vehicles are heavy. The electric cars and other vehicles are parked. Motorcycles too.",
        "Solar panels and wind turbines are the renewable sources of the power grid.",
    ],
    [
        "The cars are parked near the panels. The turbines are turning.",
        "Tennis is a game for the two. The sports are watched by many.",
    ],
]


class _Query:
    """Joins rows by their ids; conditions are ignored, as every test holds one collection only."""

    def __init__(self, session, entities):
        self.session, self.entities = session, entities

    def filter(self, *_args):
        return self

    join = order_by = filter

    def all(self):
        # A column such as ConceptOccurrence.chunk_id knows its model, a model stands for the whole row.
        models = [entity if isinstance(entity, type) else entity.class_ for entity in self.entities]
        rows = self.session.of(models[0])
        if len(models) == 1:
            return rows
        chunks = {str(chunk.id): chunk for chunk in self.session.of(DocumentChunk)}
        joined = [{ConceptOccurrence: row, DocumentChunk: chunks[str(row.chunk_id)]} for row in rows]
        return [
            tuple(
                found[model] if isinstance(entity, type) else getattr(found[model], entity.key)
                for entity, model in zip(self.entities, models)
            )
            for found in joined
        ]

    def first(self):
        return next(iter(self.all()), None)

    def delete(self, **_kwargs):
        self.session.rows[self.entities[0]] = []


class _Session:
    def __init__(self):
        self.rows = {}

    def of(self, model):
        return self.rows.setdefault(model, [])

    def add(self, row):
        self.of(type(row)).append(row)

    def add_all(self, rows):
        for row in rows:
            self.add(row)

    def query(self, *entities):
        return _Query(self, entities)

    def commit(self):
        pass

    flush = commit


@pytest.fixture
def pipeline(monkeypatch):
    words = small_lexicon()
    for module in (term_extraction, text_relations):
        monkeypatch.setattr(module, "load_spacy", lambda lang: None)
    for module in (term_extraction, build_generation, lexicon):
        monkeypatch.setattr(module, "load_lexicon", lambda: words)
    monkeypatch.setattr(build_generation, "encode_texts", word_vectors)

    def run(documents=DOCUMENTS, lang="en", **params):
        session = _Session()
        job, version = Job(id=uuid.uuid4(), status="RUNNING"), TaxonomyVersion(id=uuid.uuid4(), status="NEW")
        session.add_all([job, version])
        for texts in documents:
            document = Document(id=uuid.uuid4(), status="PARSED")
            session.add(document)
            for i, text in enumerate(texts):
                session.add(DocumentChunk(id=uuid.uuid4(), document_id=document.id, chunk_index=i, text=text, lang=lang))
        message = {
            "jobId": job.id,
            "collectionId": uuid.uuid4(),
            "taxonomyVersionId": version.id,
            "params": {"min_freq": 2, "min_doc_freq": 1, "min_term_quality_score": 0, "llm_edge_judge_enabled": False, **params},
        }
        for stage in (term_extraction.handle_terms, taxonomy_builder.handle_build, evaluation.handle_evaluate):
            stage(session, message)
        return session

    return run


def _edges(session):
    labels = {concept.id: concept.canonical for concept in session.of(Concept)}
    return {(labels[edge.parent_concept_id], labels[edge.child_concept_id]): edge for edge in session.of(TaxonomyEdge)}


def _messages(session, level="INFO"):
    return [event.message for event in session.of(JobEvent) if event.level == level]


STATED = {
    ("vehicle", "electric cars"),
    ("vehicle", "cargo trucks"),
    ("vehicle", "motorcycle"),
    ("renewable sources", "solar panels"),
    ("renewable sources", "wind turbines"),
    ("sport", "tennis"),
    ("sport", "football"),
}


def test_taxonomy_is_one_tree_that_holds_what_the_texts_say(pipeline):
    session = pipeline()
    edges = _edges(session)

    assert STATED <= set(edges)
    assert {("entity", "human-made object"), ("human-made object", "vehicle"), ("action or activity", "sport")} <= set(edges)
    parents = {child: parent for parent, child in edges}
    assert len(parents) == len(edges)
    assert {parent for parent, _ in edges} - set(parents) == {"entity"}

    (known,) = edges["sport", "tennis"].evidence
    assert (known["method"], known["definition"]) == ("lexicon", "a game with rackets and a ball")
    (stated,) = edges["renewable sources", "solar panels"].evidence
    assert stated["snippet"] == "Renewable sources such as solar panels and wind turbines are cheap."


def test_stages_report_what_they_did(pipeline):
    session = pipeline()

    messages = _messages(session)
    assert "Hearst patterns found 7 relations across langs={'en': 11}" in messages
    assert f"After post-processing: {len(_edges(session))} edges" in messages
    assert f"Taxonomy build complete: {len(_edges(session))} edges, method=hybrid" in messages
    (summary,) = (message for message in messages if message.startswith("Tree: "))
    placed, _, left_out = summary.partition("; no class found for: ")
    assert placed == "Tree: 10 of 16 terms placed, 3 classes added"
    linked = {label for edge in _edges(session) for label in edge}
    assert set(left_out.split(", ")) == {c.canonical for c in session.of(Concept)} - linked
    (version,) = session.of(TaxonomyVersion)
    assert version.status == "READY"
    structural = version.quality_metrics["structural"]
    assert (structural["total_concepts"], structural["added_classes"], structural["root_count"]) == (16, 3, 1)
    assert structural["coverage"] == 10 / 16


def test_class_that_more_documents_state_comes_first(pipeline):
    documents = [["New devices such as zorbs."], ["Fast vehicles such as zorbs."], ["Old vehicles such as zorbs. The device."]]

    assert ("vehicle", "zorbs") in _edges(pipeline(documents))


def test_language_without_a_lexicon_does_not_stop_the_build(pipeline):
    assert ("sports", "tennis") in _edges(pipeline(lang="de"))


def test_added_classes_are_concepts_without_mentions(pipeline):
    session = pipeline()

    mentioned = {row.concept_id for row in session.of(ConceptOccurrence)}
    added = [c for c in session.of(Concept) if c.id not in mentioned]
    assert {c.canonical for c in added} == {"entity", "human-made object", "action or activity"}
    assert {(c.lang, c.score, tuple(c.surface_forms) == (c.canonical,)) for c in added} == {("en", 0.0, True)}


def test_capital_letters_tell_names_from_common_nouns():
    words = small_lexicon(CLASSES + "6 | newton | device | a unit of force\n18 | Newton | person | an English physicist\n")

    def senses(label):
        return set(build_generation._senses_of(Concept(canonical=label, lang="en", surface_forms=[label]), words))

    assert senses("newton") == {sense(words, "newton")}
    assert senses("Newton") == {sense(words, "Newton")}
    assert senses("paris") == {sense(words, "Paris")}


def test_other_forms_and_the_head_noun_have_senses_too():
    words = small_lexicon(CLASSES + "7 | asset | cognition | a useful quality\n21 | assets | artifact | what one owns\n23 | lm | group | light\n")

    senses = build_generation._senses_of(Concept(canonical="asset", lang="en", surface_forms=["asset", "assets"]), words)
    assert set(senses) == {sense(words, "asset"), sense(words, "assets")}

    assert set(build_generation._senses_of_head("wild cat", ["cat"], words, "en")) == {sense(words, "cat")}
    assert build_generation._senses_of_head("trained LM", ["LM"], words, "en") == {}  # not about light


def test_only_stated_relations_on_request(pipeline):
    session = pipeline(method_taxonomy="hearst")

    assert set(_edges(session)) == STATED
    assert len(session.of(Concept)) == 16


def test_without_the_text_encoder_senses_are_still_chosen(pipeline, monkeypatch):
    def offline(texts):
        raise OSError("no connection")

    monkeypatch.setattr(build_generation, "encode_texts", offline)

    session = pipeline()

    assert STATED <= set(_edges(session))
    assert any("No text encoder (no connection)" in message for message in _messages(session, "WARN"))


@pytest.fixture
def language_model(monkeypatch):
    """A chat endpoint that knows better: football is no sport."""
    prompts = []

    def reply(request):
        prompt = json.loads(request.content)["messages"][-1]["content"]
        prompts.append(prompt)
        if "Child: football" in prompt:
            answer = {"decision": "reject", "confidence": 0.97, "relation": "related", "rejection_category": "not_subtype"}
        else:
            answer = {"decision": "accept", "confidence": 0.95, "relation": "is_a"}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(reply), **kwargs))
    return prompts


def test_language_model_may_reject_an_edge(pipeline, language_model):
    session = pipeline(llm_edge_judge_enabled=True)
    edges = _edges(session)

    assert STATED - set(edges) == {("sport", "football")}
    assert edges["action or activity", "football"].evidence[0]["llm"]["rejected_parent"] == "sport"
    assert edges["sport", "tennis"].evidence[0]["llm"]["decision"] == "accept"
    assert any("Tennis, football and other sports are popular." in prompt for prompt in language_model)
    assert session.of(TaxonomyVersion)[0].quality_metrics["precision_proxy"]["llm_reject_selected_count"] == 0


def test_building_again_replaces_the_edges(pipeline):
    session = pipeline()
    before, concepts = set(_edges(session)), len(session.of(Concept))
    message = {"jobId": session.of(Job)[0].id, "collectionId": uuid.uuid4(), "taxonomyVersionId": session.of(TaxonomyVersion)[0].id}

    taxonomy_builder.handle_build(session, {**message, "params": {"llm_edge_judge_enabled": False}})

    assert set(_edges(session)) == before
    assert len(session.of(TaxonomyEdge)) == len(before)
    assert len(session.of(Concept)) == concepts  # the added classes are used again
