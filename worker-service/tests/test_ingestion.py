"""
Unit tests for ingestion — chunking logic.
"""
from app.pipeline.ingestion import (
    _clean_extracted_text,
    _drop_structural_noise,
    _is_structural_noise_chunk,
    _merge_short_chunks,
    split_into_chunks,
)


class TestSplitIntoChunks:
    def test_simple_paragraphs(self):
        text = "First paragraph here.\n\nSecond paragraph here."
        chunks = split_into_chunks(text, max_size=500)
        assert len(chunks) == 2
        assert chunks[0]["text"] == "First paragraph here."
        assert chunks[1]["text"] == "Second paragraph here."

    def test_long_paragraph_splits(self):
        # Use sentence boundaries so the splitter can break the paragraph.
        long_text = " ".join(["Word sentence." for _ in range(80)])
        chunks = split_into_chunks(long_text, max_size=200)
        assert len(chunks) > 1
        for chunk in chunks:
            assert len(chunk["text"]) <= 200 + 50  # allow some overshoot

    def test_empty_text(self):
        chunks = split_into_chunks("", max_size=500)
        assert chunks == []

    def test_offsets_present(self):
        text = "Paragraph one.\n\nParagraph two.\n\nParagraph three."
        chunks = split_into_chunks(text, max_size=500)
        for chunk in chunks:
            assert "char_start" in chunk
            assert "char_end" in chunk
            assert chunk["char_end"] >= chunk["char_start"]


class TestCleanExtractedText:
    def test_removes_known_headers_and_wiki_banner(self):
        text = (
            "Source: example\n"
            "Title: Sample title\n"
            "From Wikipedia\n"
            "Actual content line.\n"
        )

        cleaned = _clean_extracted_text(text)

        assert "Source:" not in cleaned
        assert "Title:" not in cleaned
        assert "Wikipedia" not in cleaned
        assert "Actual content line." in cleaned

    def test_replaces_null_bytes_and_trims_spacing(self):
        text = "Alpha\x00Beta\n\n\nGamma"

        cleaned = _clean_extracted_text(text)

        assert "\x00" not in cleaned
        assert "Alpha Beta" in cleaned
        assert "\n\n\n" not in cleaned

    def test_normalizes_pdf_layout_noise_ligatures_and_wrapped_lines(self):
        text = (
            "9\n1\n0\n2\nv\ni\nX\nr\na\n"
            "Recent work has demon-\nstrated strong efﬁciency gains.\n"
            "(cid:80) should disappear.\n"
        )

        cleaned = _clean_extracted_text(text)

        assert "v i X r a" not in cleaned
        assert "demonstrated" in cleaned
        assert "efficiency" in cleaned
        assert "(cid:" not in cleaned

    def test_structural_noise_chunk_detection_catches_contents_and_reference_lists(self):
        assert _is_structural_noise_chunk("Contents 1 Introduction 2 Approach 3 Results") is True
        assert _is_structural_noise_chunk("[1] Ref one [2] Ref two [3] Ref three") is True
        assert _is_structural_noise_chunk("Attention mechanisms improve translation quality.") is False


    def test_letters_are_composed_and_stress_marks_dropped(self):
        assert _clean_extracted_text("бол\u0435\u0301знь cafe\u0301 и\u0306од") == "болезнь caf\u00e9 \u0439од"

    def test_hyphen_at_a_line_break_stays_only_in_real_compounds(self):
        text = "We demon-\nstrated few-\nshot learning. Few-shot learning works."

        assert _clean_extracted_text(text) == "We demonstrated few-shot learning. Few-shot learning works."


class TestDropStructuralNoise:
    REFERENCE = "J. Devlin, M. Chang, K. Lee. BERT: Pre-training of transformers. In Proceedings of NAACL, 2019."

    def _kept(self, *texts):
        return [chunk["text"] for chunk in _drop_structural_noise([{"text": text} for text in texts])]

    def test_bibliography_is_removed_and_the_appendix_after_it_is_kept(self):
        body, appendix = "Robots learn from data.", "Appendix A describes the robots."

        assert self._kept(body, "References", self.REFERENCE, appendix) == [body, appendix]
        assert self._kept(body, "References " + self.REFERENCE, self.REFERENCE) == [body]
        entry = "Молочные продукты // Большая энциклопедия: гл. ред. А. М. Прохоров. 3-е изд. М., 1978."
        assert self._kept(body, "Литература " + entry, entry) == [body]

    def test_same_words_outside_a_bibliography_are_text(self):
        mention = "References to neural models appear in the journal Nature since 2010."
        prose = "In 2019, dogs, cats, birds, fish, and horses were studied."

        assert self._kept(mention, self.REFERENCE, prose) == [mention, self.REFERENCE, prose]
        for text in (
            "Contents of volcanic gas vary with depth.",
            "[12] showed that glaciers move faster in summer.",
            "References to https://example.org appear in the journal Nature since 2010.",
        ):
            assert self._kept(text) == [text]

    def test_bibliography_ends_where_prose_begins(self):
        prose = "The robots were trained for a week and tested in a room that they had not seen before. " * 3
        example = "In 2019, dogs, cats, birds, fish, and horses were studied."

        kept = self._kept("References", self.REFERENCE, "[7] Smith J. Robots. 2015", "17", prose, prose, prose, example)

        assert kept == ["17", prose, prose, prose, example]


class TestMergeShortChunks:
    def test_merges_adjacent_short_chunks_when_under_limit(self):
        chunks = [
            {"text": "short", "char_start": 0, "char_end": 5},
            {"text": "tiny", "char_start": 6, "char_end": 10},
            {"text": "this chunk is long enough", "char_start": 11, "char_end": 35},
        ]

        merged = _merge_short_chunks(chunks, max_size=40, min_chars=8)

        assert len(merged) == 2
        # A line break keeps the two paragraphs from reading as one sentence.
        assert merged[0]["text"] == "short\ntiny"
        assert merged[0]["char_start"] == 0
        assert merged[0]["char_end"] == 10
