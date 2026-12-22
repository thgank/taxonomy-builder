from types import SimpleNamespace

from app.pipeline.term_extraction_cleaning import (
    compile_term_pattern,
    concept_quality_flags,
    functional_terms_for_lang,
    has_hard_concept_flags,
    is_generic_anchor_term,
    is_functional_phrase,
    is_noise_term,
    is_noise_token,
    normalize_term,
)


class _FakeToken:
    def __init__(self, text: str, lemma: str | None = None, pos: str = "NOUN"):
        self.text = text
        self.lemma_ = lemma or text.lower()
        self.pos_ = pos
        self.is_punct = False
        self.is_space = False


class _FakeNlp:
    def __init__(self, token_map: dict[str, list[_FakeToken]]):
        self.token_map = token_map

    def __call__(self, text: str):
        return self.token_map.get(
            text,
            [_FakeToken(part) for part in text.split()],
        )


def test_compile_term_pattern_matches_whole_terms_case_insensitively():
    pattern = compile_term_pattern("bank")

    assert pattern.search("Commercial Bank services") is not None
    assert pattern.search("banking sector") is None


def test_is_noise_token_flags_stopwords_and_short_numeric_tokens():
    assert is_noise_token("and") is True
    assert is_noise_token("12") is True
    assert is_noise_token("a1") is True
    assert is_noise_token("battery") is False


def test_is_noise_term_uses_pos_signal_for_single_verbs():
    fake_nlp = _FakeNlp({"optimize": [_FakeToken("optimize", pos="VERB")]})

    assert is_noise_term("optimize", fake_nlp) is True
    assert is_noise_term("battery storage", fake_nlp) is False


def test_is_functional_phrase_detects_function_heavy_phrases_and_kazakh_tails():
    fake_nlp = _FakeNlp(
        {
            "for and": [
                _FakeToken("for", pos="ADP"),
                _FakeToken("and", pos="CCONJ"),
            ]
        }
    )

    assert functional_terms_for_lang("ru")
    assert is_functional_phrase("for and", "en", fake_nlp) is True
    assert is_functional_phrase("энергия сақтау болу", "kk") is True
    assert is_functional_phrase("battery storage", "en", fake_nlp) is False


def test_normalize_term_lemmatizes_and_removes_generic_connectors():
    fake_nlp = _FakeNlp(
        {
            "commercial banks": [
                _FakeToken("Commercial", lemma="commercial"),
                _FakeToken("Banks", lemma="bank"),
            ]
        }
    )

    assert normalize_term("Commercial Banks", fake_nlp) == "commercial bank"
    assert normalize_term("service and bank") == "bank"
    assert normalize_term("12345") is None


def test_concept_quality_flags_detect_contextual_and_artifact_terms():
    assert "contextual_phrase" in concept_quality_flags("each model")
    assert "contextual_phrase" in concept_quality_flags("every task")
    assert "contextual_phrase" in concept_quality_flags("how much")
    assert "contextual_phrase" in concept_quality_flags("all tasks")
    assert "contextual_phrase" in concept_quality_flags("full attention")
    assert "contextual_phrase" in concept_quality_flags("right context")
    assert "truncated_fragment" in concept_quality_flags("sentence embed")
    assert "document_artifact" in concept_quality_flags("see appendix")
    assert "evaluation_artifact" in concept_quality_flags("outperforms bert")
    assert "evaluation_artifact" in concept_quality_flags("choice qa")
    assert "evaluation_artifact" in concept_quality_flags("per dataset")
    assert "evaluation_artifact" in concept_quality_flags("success rate")
    assert "document_artifact" in concept_quality_flags("correct answer")
    assert "weak_single_anchor" in concept_quality_flags("choices")
    assert "weak_single_anchor" in concept_quality_flags("model")
    assert is_generic_anchor_term("model") is True
    assert has_hard_concept_flags("model") is False
    assert has_hard_concept_flags("full attention") is True
    assert concept_quality_flags("attention mechanisms") == set()
