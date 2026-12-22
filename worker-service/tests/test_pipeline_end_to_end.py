"""Terms and build stages one after another on a small collection, with rows kept in memory and no language model."""
from __future__ import annotations

import json
import uuid
import zlib

import httpx
import numpy as np
import pytest

from app.db import (
    Concept,
    ConceptOccurrence,
    Document,
    DocumentChunk,
    Job,
    JobEvent,
    TaxonomyEdge,
    TaxonomyEdgeCandidate,
    TaxonomyVersion,
)
from app.pipeline import taxonomy_builder, taxonomy_embedding, taxonomy_linking, term_extraction
from app.pipeline.taxonomy_build import connectivity_semantic, text_relations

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


def _letter_vectors(texts, **_kwargs):
    """Words that share letters get similar vectors, which is enough to have something to cluster and to link."""
    vectors = np.zeros((len(texts), 24))
    for row, text in enumerate(texts):
        for i in range(len(text) - 1):
            vectors[row, zlib.crc32(text[i : i + 2].lower().encode()) % 24] += 1
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-9)


@pytest.fixture
def pipeline(monkeypatch):
    for module in (term_extraction, text_relations):
        monkeypatch.setattr(module, "load_spacy", lambda lang: None)
    for module in (taxonomy_embedding, taxonomy_linking, connectivity_semantic):
        monkeypatch.setattr(module, "encode_texts", _letter_vectors)

    def run(**params):
        session = _Session()
        job, version = Job(id=uuid.uuid4(), status="RUNNING"), TaxonomyVersion(id=uuid.uuid4(), status="NEW")
        session.add_all([job, version])
        for texts in DOCUMENTS:
            document = Document(id=uuid.uuid4(), status="PARSED")
            session.add(document)
            for i, text in enumerate(texts):
                session.add(DocumentChunk(id=uuid.uuid4(), document_id=document.id, chunk_index=i, text=text, lang="en"))
        message = {
            "jobId": job.id,
            "collectionId": uuid.uuid4(),
            "taxonomyVersionId": version.id,
            "params": {"min_freq": 2, "min_doc_freq": 1, "min_term_quality_score": 0, "llm_edge_judge_enabled": False, **params},
        }
        term_extraction.handle_terms(session, message)
        taxonomy_builder.handle_build(session, message)
        return session

    return run


def _edges(session):
    labels = {concept.id: concept.canonical.lower() for concept in session.of(Concept)}
    return {(labels[edge.parent_concept_id], labels[edge.child_concept_id]): edge for edge in session.of(TaxonomyEdge)}


STATED = {
    ("vehicles", "electric cars"),
    ("vehicles", "cargo trucks"),
    ("vehicles", "motorcycles"),
    ("renewable sources", "solar panels"),
    ("renewable sources", "wind turbines"),
    ("sports", "tennis"),
    ("sports", "football"),
}


def test_taxonomy_holds_what_the_texts_say(pipeline):
    session = pipeline()
    edges = _edges(session)

    assert STATED <= set(edges)
    evidence = edges["renewable sources", "solar panels"].evidence
    assert evidence[0]["snippet"] == "Renewable sources such as solar panels and wind turbines are cheap."
    assert session.of(TaxonomyVersion)[0].status == "READY"
    messages = [event.message for event in session.of(JobEvent)]
    assert any(message.startswith("Hearst patterns found") for message in messages)
    assert f"Taxonomy build complete: {len(edges)} edges, method=hybrid" in messages
    accepted = {(row.parent_label.lower(), row.child_label.lower()) for row in session.of(TaxonomyEdgeCandidate) if row.decision == "accepted"}
    assert STATED <= accepted


@pytest.mark.parametrize(
    "params",
    [
        {"method_taxonomy": "hearst"},
        {"enable_stage_c_global_optimizer": True},
        {"global_selector_enabled": True, "evidence_linking_enabled": True},
        {
            "orphan_linking_enabled": True,
            "component_bridging_enabled": True,
            "anchor_bridging_enabled": True,
            "connectivity_repair_enabled": True,
            "orientation_sanity_enabled": True,
            "root_consolidation_enabled": True,
            "coverage_recovery_enabled": True,
        },
    ],
    ids=["hearst", "stage_c", "selector", "similarity_stages"],
)
def test_optional_stages_keep_the_stated_relations_and_a_valid_graph(pipeline, params):
    session = pipeline(**params)
    edges = _edges(session)

    assert STATED <= set(edges)
    assert len(edges) == len(session.of(TaxonomyEdge))
    parents = {}
    for parent, child in edges:
        parents.setdefault(child, set()).add(parent)

    def depth(label, below=()):
        assert label not in below, "cycle"
        return max((1 + depth(parent, (*below, label)) for parent in parents.get(label, ())), default=0)

    assert max(map(depth, parents)) <= 6


def test_embedding_method_needs_no_stated_relations(pipeline):
    session = pipeline(method_taxonomy="embedding")

    methods = {item["method"] for edge in session.of(TaxonomyEdge) for item in edge.evidence}
    assert "hearst" not in methods
    assert session.of(TaxonomyVersion)[0].status == "READY"


@pytest.fixture
def language_model(monkeypatch):
    """A chat endpoint that knows football is no sport and that wind is a renewable source."""
    prompts = []

    def reply(request):
        prompt = json.loads(request.content)["messages"][-1]["content"]
        prompts.append(prompt)
        if prompt.startswith("Cluster:"):
            answer = {"edges": [{"parent": "Renewable sources", "child": "wind", "confidence": 0.95, "relation": "is_a"}]}
            answer["edges"][0].update(parent_is_broader_class=True, child_is_subtype=True, rejection_category="none")
        elif "football" in prompt.lower().split("evidence")[0]:
            answer = {"decision": "reject", "confidence": 0.97, "relation": "related", "rejection_category": "not_subtype"}
        else:
            answer = {"decision": "accept", "confidence": 0.95, "relation": "is_a"}
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer)}}]})

    client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(reply), **kwargs))
    return prompts


def test_language_model_judges_relations_by_their_sentence(pipeline, language_model):
    session = pipeline(llm_edge_judge_enabled=True, llm_min_risk_score=0)
    edges = _edges(session)

    assert STATED - set(edges) == {("sports", "football")}
    assert edges["sports", "tennis"].evidence[0]["llm"]["decision"] == "accept"
    assert any("Sports such as tennis and football are popular." in prompt for prompt in language_model)


def test_edges_planned_by_a_language_model_do_not_replace_the_stated_ones(pipeline, language_model):
    session = pipeline(
        llm_edge_judge_enabled=True, enable_stage_c_global_optimizer=True, stage_c_llm_cluster_planner_enabled=True
    )

    assert any(prompt.startswith("Cluster:") for prompt in language_model)
    assert STATED <= set(_edges(session))


def test_building_again_replaces_the_edges(pipeline, monkeypatch):
    session = pipeline()
    before = set(_edges(session))
    message = {"jobId": session.of(Job)[0].id, "collectionId": uuid.uuid4(), "taxonomyVersionId": session.of(TaxonomyVersion)[0].id}

    taxonomy_builder.handle_build(session, {**message, "params": {"llm_edge_judge_enabled": False}})

    assert set(_edges(session)) == before
    assert len(session.of(TaxonomyEdge)) == len(before)


def test_ranker_without_its_model_is_reported(pipeline):
    session = pipeline(edge_ranker_enabled=True, edge_ranker_model_path="data/models/none.joblib")

    assert any(event.level == "WARN" and "ranker" in event.message for event in session.of(JobEvent))
    assert STATED <= set(_edges(session))
