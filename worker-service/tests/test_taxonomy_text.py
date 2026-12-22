import pytest

from app.pipeline.taxonomy_text import is_low_quality_label, normalize_candidate


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  Commercial   BANK  ", "commercial bank"),
        ("type", None),
        ("a", None),
        ("!!!", None),
        ("в том числе", None),
        ("common service", None),
        ("type of bank", "of bank"),
    ],
)
def test_normalize_candidate(text, expected):
    assert normalize_candidate(text) == expected


@pytest.mark.parametrize(
    "label",
    ["", "kw", "doi 10", "x1", "12ab", "arxiv preprint", "one two three four five", "a b a", "which", "ab", "kw mw", "около"],
)
def test_low_quality_labels(label):
    assert is_low_quality_label(label) is True


@pytest.mark.parametrize("label", ["commercial bank", "robot", "GPT-3", "нервная система"])
def test_meaningful_labels(label):
    assert is_low_quality_label(label) is False
