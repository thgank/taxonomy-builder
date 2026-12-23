import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.pipeline.taxonomy_build import build_context
from app.pipeline.taxonomy_build.build_context import load_build_context, load_build_settings


def _chunk(lang):
    return SimpleNamespace(id=uuid.uuid4(), lang=lang)


def _load(monkeypatch, concepts, rows, lang_groups, params=None):
    monkeypatch.setattr(build_context, "load_chunks_by_lang", lambda session, collection_id: lang_groups)
    session = MagicMock()
    query = session.query.return_value
    query.filter.return_value = query
    query.order_by.return_value.all.return_value = concepts
    query.all.return_value = rows
    return load_build_context(session, "job-1", "col-1", "tax-1", params or {})


def test_terms_have_their_mentions_in_the_order_of_the_texts(monkeypatch):
    first, second, other = _chunk("en"), _chunk("en"), _chunk("ru")
    cat, animal = (SimpleNamespace(id=uuid.uuid4(), canonical=label) for label in ("cat", "animal"))
    rows = [(cat.id, second.id, 5, 8), (cat.id, first.id, 9, 12), (cat.id, first.id, 0, 3), (cat.id, uuid.uuid4(), 0, 3)]

    ctx = _load(monkeypatch, [cat, animal], rows, {"en": [first, second], "ru": [other]})

    assert ctx.mentions == {"cat": [(first.id, 0, 3), (first.id, 9, 12), (second.id, 5, 8)]}
    assert ctx.concepts == [cat]  # an earlier build has added "animal", no text mentions it
    assert set(ctx.concept_map) == {"cat", "animal"}
    assert (ctx.job_id, ctx.collection_id, ctx.taxonomy_version_id, ctx.dominant_lang) == ("job-1", "col-1", "tax-1", "en")


def test_classes_are_named_in_a_language_of_the_lexicon(monkeypatch):
    groups = {"de": [_chunk("de")] * 3, "kk": [_chunk("kk")] * 2, "ru": [_chunk("ru")]}

    assert _load(monkeypatch, [], [], groups).dominant_lang == "kk"
    assert _load(monkeypatch, [], [], {"de": groups["de"]}).dominant_lang == "en"


def test_job_parameters_replace_the_defaults():
    default = load_build_settings({})
    custom = load_build_settings(
        {
            "method_taxonomy": "hearst",
            "max_depth": "3",
            "quality_max_hubness": 7,
            "enforce_quality_gate": True,
            "llm_edge_judge_enabled": True,
            "llm_max_candidates_per_job": 5,
        }
    )

    assert (default.method, default.max_depth, default.enforce_quality_gate) == ("hybrid", 6, False)
    assert set(default.quality_thresholds) == set(custom.quality_thresholds)
    assert (custom.method, custom.max_depth, custom.enforce_quality_gate) == ("hearst", 3, True)
    assert custom.quality_thresholds["max_hubness"] == 7.0
    assert (custom.llm_edge_judge_enabled, custom.llm_max_candidates_per_job) == (True, 5)
