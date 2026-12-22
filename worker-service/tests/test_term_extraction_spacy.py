import sys
from types import ModuleType

import pytest

from app.pipeline.term_extraction_spacy import load_spacy


@pytest.fixture(autouse=True)
def _empty_cache():
    load_spacy.cache_clear()
    yield
    load_spacy.cache_clear()


def _install(monkeypatch, load):
    spacy = ModuleType("spacy")
    spacy.load = load
    monkeypatch.setitem(sys.modules, "spacy", spacy)


def test_model_is_loaded_once_and_without_the_slow_parts(monkeypatch):
    calls = []
    _install(monkeypatch, lambda name, exclude: calls.append((name, exclude)) or object())

    assert load_spacy("en") is load_spacy("en")
    ((_, exclude),) = calls
    assert {"parser", "ner"} <= set(exclude)


@pytest.mark.parametrize("error", [OSError("no model"), ImportError("no pymorphy3")])
def test_missing_model_is_reported_and_not_fatal(monkeypatch, error):
    def fail(name, exclude):
        raise error

    _install(monkeypatch, fail)
    assert load_spacy("ru") is None


def test_language_without_a_model():
    assert load_spacy("de") is None
