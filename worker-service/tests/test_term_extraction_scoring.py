import pytest

from app.pipeline.noun_phrases import noun_phrases
from app.pipeline.term_extraction_methods import Term, TermIndex
from app.pipeline.term_extraction_scoring import eligible_terms, residual_idf, score_terms, textrank
from tests.tagged import tagged


def _term(*chunks):
    return Term((), mentions=[(chunk, place, place + 1) for place, chunk in enumerate(chunks)])


def _index(*sentences):
    parsed = [tagged(s) for s in sentences]
    return TermIndex(parsed, [noun_phrases(tokens, "en") for tokens in parsed], ["en"] * len(parsed))


def test_eligible_terms_need_mentions_and_documents():
    index = _index("robots/Np and arms/Np", "robots/Np and arms/Np", "robots/Np and legs/Np", "robots/Np")

    assert set(eligible_terms(index, ["a", "a", "b", "c"], 2, 1)) == {("robot",), ("arm",)}
    assert set(eligible_terms(index, ["a", "a", "b", "c"], 2, 2)) == {("robot",)}
    # A single document cannot satisfy "at least two documents".
    assert set(eligible_terms(index, ["a"] * 4, 2, 2)) == {("robot",), ("arm",)}


def test_light_nouns_and_fragments_are_not_terms_on_their_own():
    index = _index(*["reinforcement/N learning/N in part/N"] * 3, "learning/N of case/N number/N", "learning/N of case/N number/N")

    # "part" says nothing, "reinforcement" is only a piece of the longer term.
    assert set(eligible_terms(index, list("abcde"), 2, 2)) == {("reinforcement", "learning"), ("learning",)}


def test_residual_idf_tells_topical_words_from_common_ones():
    assert residual_idf(2, 40, 100) > 3  # forty mentions in two documents
    assert residual_idf(33, 40, 100) == pytest.approx(0, abs=0.02)  # spread as chance would have it
    assert residual_idf(100, 100, 100) == 0.0


def test_textrank_prefers_terms_with_many_neighbours():
    terms = {("hub",): _term(0, 1, 2), ("a",): _term(0), ("b",): _term(1), ("c",): _term(2)}

    rank = textrank(terms)

    assert max(rank, key=rank.get) == ("hub",)
    assert sum(rank.values()) == pytest.approx(len(terms))
    assert textrank({}) == {}
    assert textrank({("alone",): _term(0)}) == {("alone",): 1.0}


def test_a_class_with_members_beats_an_unrelated_term_of_the_same_frequency():
    terms = {(name,): _term(0, 0, 1) for name in ("class", "x", "y", "z", "other")}
    links = [(("class",), (name,)) for name in "xyz"]

    scores = score_terms(terms, links, ["d1"] * 4 + ["d2"] * 4, "tfidf", 10)

    assert next(iter(scores)) == ("class",)
    assert scores[("class",)] > scores[("x",)] > scores[("other",)]
    assert all(0 < score < 1 for score in scores.values())


def test_links_to_dropped_terms_do_not_count():
    terms = {("strong",): _term(0, 0, 0, 1, 1), ("class",): _term(2, 3, 3), ("rare",): _term(5)}
    docs = [f"d{i}" for i in range(12)]

    scores = score_terms(terms, [(("class",), ("rare",))], docs, "tfidf", 2)

    assert list(scores) == [("strong",), ("class",)]
    assert scores == score_terms(terms, [], docs, "tfidf", 2)


def test_class_and_member_come_in_together():
    # Alone each is weaker than "other", together both are stronger.
    mentions = {"strong": (0, 0, 0, 0, 1, 1, 1), "class": (2, 3, 3), "member": (6, 7, 7), "other": (4, 4, 5, 5, 8)}
    terms = {(name,): _term(*chunks) for name, chunks in mentions.items()}
    docs = [f"d{i}" for i in range(12)]

    assert ("other",) in score_terms(terms, [], docs, "tfidf", 2)
    assert set(score_terms(terms, [(("class",), ("member",))], docs, "tfidf", 3)) == {("strong",), ("class",), ("member",)}


@pytest.mark.parametrize("method", ["tfidf", "textrank", "both"])
def test_every_method_respects_the_limit(method):
    terms = {(f"t{i}",): _term(*range(i + 1), 0) for i in range(6)}
    scores = score_terms(terms, [], [f"d{i}" for i in range(6)], method, 3)

    assert len(scores) == 3
    assert list(scores.values()) == sorted(scores.values(), reverse=True)


def test_single_chunk_collection_and_empty_input():
    assert score_terms({}, [], [], "both", 5) == {}
    assert score_terms({("a",): _term(0, 0)}, [], ["d"], "both", 5) == {("a",): 0.5}


def test_a_few_short_texts_still_give_terms():
    # Nothing is repeated within a document, so no term stands out, and yet the texts have a subject.
    index = _index(*["the robot/N arm/N and a sensor/N"] * 3)
    chunk_docs = ["a", "b", "c"]

    scores = score_terms(eligible_terms(index, chunk_docs, 2, 2), [], chunk_docs, "both", 10)

    assert set(scores) == {("robot", "arm"), ("sensor",)}
    assert min(scores.values()) >= 0.4  # the default cut-off of the stage
