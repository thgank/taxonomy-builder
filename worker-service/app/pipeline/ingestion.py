"""
Ingestion / Parsing worker
──────────────────────────
Extracts text from PDF / DOCX / HTML / TXT documents,
splits into chunks, and stores in DB.
"""
from __future__ import annotations

import os
import re
import unicodedata
import uuid
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.config import config
from app.db import Document, DocumentChunk
from app.job_helper import (
    update_job_status, add_job_event, is_job_cancelled,
)
from app.logger import get_logger

log = get_logger(__name__)
HEADER_PREFIXES = (
    "source:",
    "language:",
    "title:",
    "url:",
    "retrieved:",
    "author:",
    "authors:",
    "категория:",
    "источник:",
    "тілі:",
    "дереккөз:",
)
WIKI_BANNER_PATTERNS = (
    re.compile(r"^from wikipedia\b", re.IGNORECASE),
    re.compile(r"^материал из википедии\b", re.IGNORECASE),
)
LIGATURE_REPLACEMENTS = str.maketrans(
    {
        "ﬁ": "fi",
        "ﬂ": "fl",
        "ﬀ": "ff",
        "ﬃ": "ffi",
        "ﬄ": "ffl",
        "–": "-",
        "—": "-",
        "−": "-",
        "\u00ad": "",
        # Stress marks of Russian dictionaries, "боле́знь": the letters that have a composed form are composed by now.
        "\u0300": "",
        "\u0301": "",
    }
)
SINGLE_CHAR_LAYOUT_LINE_RE = re.compile(r"^(?:[A-Za-z0-9]|\]|\[|\.|:|\+|-)$")
PAGE_NUMBER_LINE_RE = re.compile(r"^\d{1,3}$")
VERTICAL_ARXIV_STAMP_RE = re.compile(
    r"(?:\b[\w\]\[\.:+\-]\b\s+){8,}v\s+i\s+X\s+r\s+a\b",
    re.IGNORECASE,
)
INLINE_ARXIV_ID_RE = re.compile(
    r"\barXiv:\s*\d{4}\.\d{4,5}(?:v\d+)?\s*\[[^\]]+\]",
    re.IGNORECASE,
)
CID_MARKER_RE = re.compile(r"\(cid:\d+\)")
REFERENCE_PARAGRAPH_RE = re.compile(r"^\[\d+\]\s+(?![a-zа-яё])")  # not "[12] showed that ..."
REFERENCES_HEADING_RE = re.compile(
    r"^(?:\d+\.?\s+)?(?:references|bibliography|works cited|литература|список (?:использованной )?литературы"
    r"|список источников|(?:пайдаланылған )?әдебиеттер(?: тізімі)?)\b[\s:.]*",
    re.IGNORECASE,
)
YEAR_RE = re.compile(r"\b(?:19|20)\d{2}[a-z]?\b")
VENUE_RE = re.compile(
    r"arxiv|preprint|proceedings|conference|journal|transactions|association for|advances in|\bpp\.|https?:|\bdoi\b"
    r"|издательство|вестник|журнал|изд\.",
    re.IGNORECASE,
)
INITIAL_RE = re.compile(r"\b[A-ZА-ЯЁ]\.(?=[\s,])")
ENTRY_START_RE = re.compile(rf"^[\[\d]|\s//\s|{INITIAL_RE.pattern}")  # "Title // Encyclopedia" is the Russian style
HYPHEN_PAIR_RE = re.compile(r"(?=(?<![^\W\d_])([^\W\d_]+)-([^\W\d_]+))")
LINE_BREAK_HYPHEN_RE = re.compile(r"([^\W\d_]+)-\n([^\W\d_]+)")
BLOCK_TAGS = (
    "address article aside blockquote dd div dl dt figcaption figure h1 h2 h3 h4 h5 h6 li main ol p pre section "
    "table td th title tr ul"
).split()
# Alone, or followed by numbers of sections and pages: "Contents of volcanic gas vary" is a sentence.
CONTENTS_PARAGRAPH_RE = re.compile(r"^contents\b[\s:.]*(?:$|\d|[^.!?]*\d$|.*(?:\.\s?){4})", re.IGNORECASE)

# ── Text extractors ──────────────────────────────────────

def extract_text_pdf(filepath: str) -> str:
    from pdfminer.high_level import extract_text
    return extract_text(filepath) or ""


def extract_text_docx(filepath: str) -> str:
    from docx import Document as DocxDocument
    doc = DocxDocument(filepath)
    return "\n\n".join(p.text for p in doc.paragraphs if p.text.strip())


def extract_text_html(filepath: str) -> str:
    from bs4 import BeautifulSoup, NavigableString
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        soup = BeautifulSoup(f.read(), "lxml")
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()
    # Only block elements end a paragraph; a link or bold text sits inside a sentence.
    for node in soup.find_all(string=True):
        if type(node) is NavigableString:  # comments and the doctype are its subclasses
            node.replace_with(re.sub(r"\s+", " ", node))
    for tag in soup.find_all([*BLOCK_TAGS, "br"]):
        tag.insert_before("\n\n")
        tag.insert_after("\n\n")
    return soup.get_text().strip()


def extract_text_plain(filepath: str) -> str:
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


EXTRACTORS: dict[str, Any] = {
    "application/pdf": extract_text_pdf,
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": extract_text_docx,
    "text/html": extract_text_html,
    "text/plain": extract_text_plain,
}


def _clean_extracted_text(text: str) -> str:
    if not text:
        return ""
    if "\x00" in text:
        text = text.replace("\x00", " ")
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0c", "\n\n")
    text = unicodedata.normalize("NFC", text).translate(LIGATURE_REPLACEMENTS)
    text = CID_MARKER_RE.sub(" ", text)
    text = INLINE_ARXIV_ID_RE.sub(" ", text)
    cleaned_lines: list[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            cleaned_lines.append("")
            continue
        low = line.lower()
        if config.strip_document_headers and low.startswith(HEADER_PREFIXES):
            continue
        if any(pat.match(line) for pat in WIKI_BANNER_PATTERNS):
            continue
        if PAGE_NUMBER_LINE_RE.fullmatch(line):
            continue
        if SINGLE_CHAR_LAYOUT_LINE_RE.fullmatch(line):
            continue
        cleaned_lines.append(line)

    cleaned = "\n".join(cleaned_lines)
    cleaned = VERTICAL_ARXIV_STAMP_RE.sub(" ", cleaned)
    cleaned = _join_hyphenated_lines(cleaned)
    cleaned = re.sub(r"(?<!\n)\n(?!\n)", " ", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
    return cleaned.strip()


def _join_hyphenated_lines(text: str) -> str:
    """ "demon-\\nstrated" loses the hyphen, "few-\\nshot" keeps it if the text writes "few-shot" elsewhere."""
    if "-\n" not in text:
        return text
    low = text.lower()
    compounds = Counter(HYPHEN_PAIR_RE.findall(low))
    words = Counter(re.findall(r"[^\W\d_]+", low))

    def join(match: re.Match) -> str:
        left, right = match[1].lower(), match[2].lower()
        return f"{match[1]}{'-' if compounds[left, right] > words[left + right] else ''}{match[2]}"

    return LINE_BREAK_HYPHEN_RE.sub(join, text)


def _is_reference_entry(text: str) -> bool:
    return bool(YEAR_RE.search(text)) and (
        bool(VENUE_RE.search(text)) or len(INITIAL_RE.findall(text)) >= 2 or (text.count(",") >= 4 and len(text) < 400)
    )


def _opens_references(text: str) -> bool:
    """The heading, alone or together with the first entries: "References [1] A. Author ..."."""
    heading = REFERENCES_HEADING_RE.match(text)
    if not heading:
        return False
    rest = text[heading.end() :]
    return not rest or (bool(ENTRY_START_RE.search(rest[:100])) and _is_reference_entry(rest))


def _drop_structural_noise(chunks: list[dict]) -> list[dict]:
    """Remove contents pages and the bibliography, keep appendices that follow it."""
    kept: list[dict] = []
    in_references = False
    prose = 0  # long paragraphs since the last entry; page numbers and broken lines do not count
    for chunk in chunks:
        text = " ".join(chunk["text"].split())
        if _opens_references(text):
            in_references, prose = True, 0
        elif in_references and (REFERENCE_PARAGRAPH_RE.match(text) or _is_reference_entry(text)):
            prose = 0
        elif not _is_structural_noise_chunk(text):
            kept.append(chunk)
            prose += len(text) > 250
            in_references = in_references and prose < 3
    return kept


def _is_structural_noise_chunk(text: str) -> bool:
    normalized = " ".join((text or "").split())
    if not normalized:
        return True
    low = normalized.lower()
    if CONTENTS_PARAGRAPH_RE.match(low):
        return True
    if REFERENCE_PARAGRAPH_RE.match(normalized):
        return True
    if low.count("arxiv preprint") >= 2:
        return True
    return False


# ── Chunking ─────────────────────────────────────────────

def split_into_chunks(text: str, max_size: int | None = None) -> list[dict]:
    """
    Split text into chunks:
      1. Try paragraph boundaries first
      2. If a paragraph exceeds max_size, split by sentence / fixed size
    """
    if max_size is None:
        max_size = config.chunk_size

    paragraphs = re.split(r"\n{2,}", text)
    chunks: list[dict] = []
    offset = 0

    for para in paragraphs:
        para = para.strip()
        if not para:
            offset += 2
            continue

        if len(para) <= max_size:
            chunks.append({
                "text": para,
                "char_start": offset,
                "char_end": offset + len(para),
            })
        else:
            # split long paragraphs by sentences or fixed windows
            sentences = re.split(r"(?<=[.!?])\s+", para)
            buffer = ""
            buf_start = offset
            for sent in sentences:
                if len(buffer) + len(sent) + 1 > max_size and buffer:
                    chunks.append({
                        "text": buffer.strip(),
                        "char_start": buf_start,
                        "char_end": buf_start + len(buffer.strip()),
                    })
                    buf_start += len(buffer)
                    buffer = ""
                buffer += sent + " "
            if buffer.strip():
                chunks.append({
                    "text": buffer.strip(),
                    "char_start": buf_start,
                    "char_end": buf_start + len(buffer.strip()),
                })

        offset += len(para) + 2  # approximate newlines

    return chunks


def _merge_short_chunks(
    chunks: list[dict],
    max_size: int,
    min_chars: int,
) -> list[dict]:
    if not chunks:
        return []
    min_chars = max(1, int(min_chars))
    merged: list[dict] = []
    buf: dict | None = None

    for chunk in chunks:
        text = str(chunk.get("text", "")).strip()
        if not text:
            continue
        current = {
            "text": text,
            "char_start": int(chunk.get("char_start", 0) or 0),
            "char_end": int(chunk.get("char_end", 0) or 0),
        }
        if buf is None:
            buf = current
            continue

        should_merge = len(buf["text"]) < min_chars or len(current["text"]) < min_chars
        if should_merge:
            # A line break, not a space: a title must not run into the first sentence.
            candidate = f"{buf['text']}\n{current['text']}"
            if len(candidate) <= max_size:
                buf["text"] = candidate
                buf["char_end"] = current["char_end"]
                continue

        merged.append(buf)
        buf = current

    if buf is not None:
        merged.append(buf)
    return merged


# ── Handler ──────────────────────────────────────────────

def handle_import(session: Session, msg: dict) -> None:
    """Process import message: parse documents → chunks → DB."""
    job_id = str(msg.get("jobId") or msg.get("job_id"))
    collection_id = str(msg.get("collectionId") or msg.get("collection_id"))
    params = msg.get("params", {})

    update_job_status(session, job_id, "RUNNING", progress=0)
    add_job_event(session, job_id, "INFO", "Import started")

    # Fetch all NEW documents in the collection
    docs = (
        session.query(Document)
        .filter(
            Document.collection_id == collection_id,
            Document.status == "NEW",
        )
        .all()
    )

    if not docs:
        add_job_event(session, job_id, "WARN", "No NEW documents to process")
        update_job_status(session, job_id, "RUNNING", progress=100)
        return

    total = len(docs)
    chunk_size_param = params.get("chunk_size", config.chunk_size)

    for idx, doc in enumerate(docs):
        if is_job_cancelled(session, job_id):
            add_job_event(session, job_id, "WARN", "Job cancelled during import")
            return

        try:
            filepath = os.path.join(config.storage_path, doc.storage_path)
            extractor = EXTRACTORS.get(doc.mime_type)
            if extractor is None:
                if config.allow_plaintext_fallback:
                    extractor = extract_text_plain
                else:
                    doc.status = "FAILED"
                    add_job_event(
                        session,
                        job_id,
                        "WARN",
                        f"Unsupported MIME type for {doc.filename}: {doc.mime_type}",
                    )
                    session.commit()
                    continue
            text = extractor(filepath)
            text = _clean_extracted_text(text)

            if not text.strip():
                doc.status = "FAILED"
                add_job_event(
                    session, job_id, "WARN",
                    f"Empty text extracted from {doc.filename}",
                )
                session.commit()
                continue

            # Delete any existing chunks for idempotency
            session.query(DocumentChunk).filter(
                DocumentChunk.document_id == doc.id
            ).delete()

            raw_chunks = _merge_short_chunks(
                _drop_structural_noise(split_into_chunks(text, max_size=int(chunk_size_param))),
                max_size=int(chunk_size_param),
                min_chars=config.chunk_min_chars,
            )

            for ci, chunk_data in enumerate(raw_chunks):
                chunk = DocumentChunk(
                    id=uuid.uuid4(),
                    document_id=doc.id,
                    chunk_index=ci,
                    text=chunk_data["text"],
                    char_start=chunk_data["char_start"],
                    char_end=chunk_data["char_end"],
                )
                session.add(chunk)

            from datetime import datetime, timezone
            doc.status = "PARSED"
            doc.parsed_at = datetime.now(timezone.utc)
            session.commit()

            add_job_event(
                session, job_id, "INFO",
                f"Parsed {doc.filename}: {len(raw_chunks)} chunks",
            )
        except Exception as exc:
            session.rollback()
            doc.status = "FAILED"
            session.commit()
            add_job_event(
                session, job_id, "ERROR",
                f"Failed to parse {doc.filename}: {exc}",
            )
            log.error("Import error for %s: %s", doc.filename, exc)

        progress = int(((idx + 1) / total) * 100)
        update_job_status(session, job_id, "RUNNING", progress=progress)

    add_job_event(session, job_id, "INFO", "Import finished")
    log.info("Import complete for collection %s", collection_id)
