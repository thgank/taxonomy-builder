from __future__ import annotations

import re

from app.db import DocumentChunk
from app.pipeline.term_extraction_constants import TOKEN_RE

_SENTENCE_END_RE = re.compile(r"[.?!]")


def pick_occurrences(
    label: str,
    mentions: list[tuple[int, int, int]],
    chunks: list[DocumentChunk],
    max_per_term: int = 20,
) -> list[dict]:
    """Mentions to store as evidence: one from every document first, then the rest up to the limit."""
    first: dict[str, tuple[int, int, int]] = {}
    rest = []
    for mention in mentions:
        document = str(chunks[mention[0]].document_id)
        if document in first:
            rest.append(mention)
        else:
            first[document] = mention
    out = []
    for number, start, end in [*first.values(), *rest][:max_per_term]:
        chunk = chunks[number]
        snippet = sentence_around(chunk.text, start, end)
        out.append(
            {
                "chunk_id": str(chunk.id),
                "snippet": snippet,
                "start_offset": start,
                "end_offset": end,
                "confidence": _confidence(label, snippet),
            }
        )
    return out


def sentence_around(text: str, start: int, end: int) -> str:
    before = max((m.end() for m in _SENTENCE_END_RE.finditer(text, 0, start)), default=0)
    after = _SENTENCE_END_RE.search(text, end)
    return re.sub(r"\s+", " ", text[before : after.end() if after else len(text)]).strip()


def _confidence(label: str, snippet: str) -> float:
    words = [t.lower() for t in TOKEN_RE.findall(label)]
    score = 0.55 + min(0.18, 0.06 * max(1, len(words))) + min(0.08, 0.03 * len(set(words)))
    if len(snippet) < 25:
        score -= 0.07
    if sum(ch.isalpha() for ch in label) / max(1, len(label)) < 0.65:
        score -= 0.08
    return round(max(0.35, min(0.96, score)), 3)
