import numpy as np
import pytest

from app.pipeline import word_senses
from app.pipeline.word_senses import choose_senses, related_terms
from tests.small_lexicon import sense, small_lexicon, word_vectors

LEXICON = small_lexicon()
BIRD, DEVICE = sense(LEXICON, "crane", 0), sense(LEXICON, "crane", 1)


def _choose(contexts, neighbours=None, encode=word_vectors):
    candidates = {term: LEXICON.senses([term], "en") for term in contexts}
    return choose_senses(candidates, contexts, neighbours or {}, LEXICON, dict.fromkeys(contexts, "en"), encode)


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [("The crane is a wading bird with long legs.", BIRD), ("The crane lifts heavy goods with a device.", DEVICE)],
)
def test_sentences_around_a_term_choose_its_sense(sentence, expected):
    senses = _choose({"crane": [sentence], "city": ["A large town."]})

    assert next(iter(senses["crane"])) == expected
    assert sum(senses["crane"].values()) == pytest.approx(1)
    assert len(senses["city"]) == 1


def test_scale_of_the_encoder_does_not_matter():
    contexts = {"crane": ["The crane is a wading bird with long legs."], "wing": ["A part of a building."]}

    def crowded(texts):  # every two texts are very similar
        return np.hstack([np.ones((len(texts), 1)), 0.1 * word_vectors(texts)])

    for term, senses in _choose(contexts).items():
        assert _choose(contexts, encode=crowded)[term] == pytest.approx(senses)


def test_terms_of_the_same_texts_choose_the_sense_together(monkeypatch):
    monkeypatch.setattr(word_senses, "USUAL", 0.01)
    contexts = {"crane": ["The crane."], "cat": ["The cat."], "dog": ["The dog."]}

    def silent(texts):
        return np.zeros((len(texts), 1))

    alone = _choose(contexts, encode=silent)
    together = _choose(contexts, {"crane": [("cat", 1.0), ("dog", 1.0), ("not in the lexicon", 1.0)]}, encode=silent)

    assert next(iter(alone["crane"])) == DEVICE  # the more frequent one
    assert next(iter(together["crane"])) == BIRD


def test_no_terms_no_senses():
    assert _choose({}, encode=lambda texts: pytest.fail("nothing to encode")) == {}


def test_related_terms_meet_more_often_than_by_chance():
    chunks = {"cat": {1, 2, 3}, "dog": {1, 2, 4}, "the": set(range(1, 9)), "car": {5, 6}, "truck": {5, 6}, "once": {1}}

    related = related_terms(chunks)

    assert [term for term, _ in related["cat"]] == ["dog"]
    assert [term for term, _ in related["car"]] == ["truck"]
    assert related["car"][0][1] > related["cat"][0][1] > 0
    assert "the" not in related and "once" not in related
