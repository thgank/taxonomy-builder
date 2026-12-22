from types import SimpleNamespace

from app.pipeline.term_extraction_occurrence import pick_occurrences, sentence_around


def _chunk(chunk_id, document_id, text):
    return SimpleNamespace(id=chunk_id, document_id=document_id, text=text)


def test_every_document_is_represented_before_the_limit():
    text = "Battery storage helps. Battery storage grows."
    chunks = [_chunk("c1", "d1", text), _chunk("c2", "d2", text)]
    mentions = [(0, 0, 15), (0, 23, 38), (1, 0, 15), (1, 23, 38)]

    found = pick_occurrences("battery storage", mentions, chunks, max_per_term=3)

    assert [row["chunk_id"] for row in found] == ["c1", "c2", "c1"]
    assert [(row["start_offset"], row["end_offset"]) for row in found] == [(0, 15), (0, 15), (23, 38)]
    assert found[2]["snippet"] == "Battery storage grows."
    assert all(0.35 <= row["confidence"] <= 0.96 for row in found)


def test_confidence_is_lower_for_short_context_and_odd_labels():
    chunks = [_chunk("c", "d", "A long enough sentence about battery storage systems."), _chunk("c", "e", "GPT-3.")]

    normal = pick_occurrences("battery storage", [(0, 29, 44)], chunks)[0]["confidence"]
    odd = pick_occurrences("GPT-3", [(1, 0, 5)], chunks)[0]["confidence"]

    assert odd < normal


def test_sentence_around_keeps_the_mention_inside_one_sentence():
    text = "It grows. Battery\nstorage is essential! More text"

    assert sentence_around(text, 10, 25) == "Battery storage is essential!"
    assert sentence_around(text, 40, 44) == "More text"
