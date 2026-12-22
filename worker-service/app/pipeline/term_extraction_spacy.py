from __future__ import annotations

from functools import lru_cache
from typing import Any

from app.config import config
from app.logger import get_logger

log = get_logger(__name__)


@lru_cache(maxsize=None)
def load_spacy(lang: str) -> Any:
    """The tagger and lemmatizer for a language, or None if there is no model for it."""
    name = {
        "en": config.spacy_model_en,
        "ru": config.spacy_model_ru,
        "kk": config.spacy_model_kk,
    }.get(lang)
    if not name:
        return None
    import spacy

    try:
        # The parser and NER take most of the time and nothing here uses them.
        return spacy.load(name, exclude=["parser", "ner", "senter"])
    except (OSError, ImportError) as exc:  # no such model, or no pymorphy3 for the Russian one
        log.warning("Cannot load spaCy model %s (python -m spacy download %s): %s", name, name, exc)
        return None
