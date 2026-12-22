import pytest

from app.pipeline.term_extraction_cleaning import concept_quality_flags


@pytest.mark.parametrize(
    ("label", "flag"),
    [
        ("each model", "contextual_phrase"),
        ("how much", "contextual_phrase"),
        ("full attention", "contextual_phrase"),
        ("right context", "contextual_phrase"),
        ("sentence embed", "truncated_fragment"),
        ("see appendix", "document_artifact"),
        ("correct answer", "document_artifact"),
        ("outperforms bert", "evaluation_artifact"),
        ("success rate", "evaluation_artifact"),
        ("model", "weak_single_anchor"),
        ("", "empty"),
    ],
)
def test_suspicious_labels_are_flagged(label, flag):
    assert flag in concept_quality_flags(label)


def test_ordinary_term_has_no_flags():
    assert concept_quality_flags("attention mechanisms") == set()
