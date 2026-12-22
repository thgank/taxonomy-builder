"""
NLP preprocessing worker
─────────────────────────
Detects the language of every chunk and stores it on the chunk row.
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from app.config import config
from app.db import Document, DocumentChunk
from app.job_helper import (
    update_job_status, add_job_event, is_job_cancelled,
)
from app.logger import get_logger

log = get_logger(__name__)

_CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
_KAZAKH_RE = re.compile(r"[әғқңөұүһі]", re.IGNORECASE)
KAZAKH_SHARE = 0.03  # Kazakh text has 10-30% of such letters; a Kazakh name inside Russian text has fewer


def detect_language(text: str) -> str:
    """The alphabet tells the supported languages apart: Latin is English, Cyrillic is Russian or Kazakh."""
    sample = (text or "")[:3000]
    letters = sum(char.isalpha() for char in sample)
    cyrillic = len(_CYRILLIC_RE.findall(sample))
    if not letters:
        return config.default_language
    if 2 * cyrillic < letters:
        lang = "en"
    else:
        lang = "kk" if len(_KAZAKH_RE.findall(sample)) > KAZAKH_SHARE * cyrillic else "ru"
    return lang if lang in config.supported_languages else config.default_language


def handle_nlp(session: Session, msg: dict) -> None:
    """Process NLP message: detect lang, annotate chunks."""
    job_id = str(msg.get("jobId") or msg.get("job_id"))
    collection_id = str(msg.get("collectionId") or msg.get("collection_id"))
    params = msg.get("params", {})

    update_job_status(session, job_id, "RUNNING", progress=0)
    add_job_event(session, job_id, "INFO", "NLP preprocessing started")

    # Get all PARSED documents in the collection
    docs = (
        session.query(Document)
        .filter(
            Document.collection_id == collection_id,
            Document.status == "PARSED",
        )
        .all()
    )

    all_chunks = []
    for doc in docs:
        chunks = (
            session.query(DocumentChunk)
            .filter(DocumentChunk.document_id == doc.id)
            .order_by(DocumentChunk.chunk_index)
            .all()
        )
        all_chunks.extend(chunks)

    if not all_chunks:
        add_job_event(session, job_id, "WARN", "No chunks to process")
        update_job_status(session, job_id, "RUNNING", progress=100)
        return

    total = len(all_chunks)
    lang_counts: dict[str, int] = {}

    for idx, chunk in enumerate(all_chunks):
        if idx % 200 == 0 and is_job_cancelled(session, job_id):
            return

        # Detect language if not set
        if not chunk.lang:
            lang = detect_language(chunk.text)
            chunk.lang = lang[:10]

        lang_counts[chunk.lang] = lang_counts.get(chunk.lang, 0) + 1

        if (idx + 1) % 100 == 0:
            session.commit()
            progress = int(((idx + 1) / total) * 100)
            update_job_status(session, job_id, "RUNNING", progress=progress)

    session.commit()

    add_job_event(
        session, job_id, "INFO",
        f"NLP finished: {total} chunks, langs: {lang_counts}",
    )
    update_job_status(session, job_id, "RUNNING", progress=100)
    log.info("NLP complete for collection %s", collection_id)
