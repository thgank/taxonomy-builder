"""
Term extraction stage: noun phrases of the collection -> ranked concepts with their occurrences.

- noun_phrases: tokens and noun phrases
- term_extraction_methods: candidates, spellings and abbreviations
- relation_patterns: which candidates name a class and which its members
- term_extraction_scoring: choice of the best candidates
- term_extraction_occurrence: mentions stored as evidence
"""
from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import config
from app.db import Concept, ConceptOccurrence, Document, DocumentChunk
from app.job_helper import add_job_event, is_job_cancelled, update_job_status
from app.logger import get_logger
from app.pipeline.lexicon import lemmatizer, load_lexicon
from app.pipeline.noun_phrases import Phrase, Token, is_name_list, noun_phrases, parse, word_usage
from app.pipeline.relation_patterns import linked_terms
from app.pipeline.term_extraction_methods import Key, Term, TermIndex
from app.pipeline.term_extraction_occurrence import pick_occurrences
from app.pipeline.term_extraction_scoring import eligible_terms, score_terms
from app.pipeline.term_extraction_spacy import load_spacy

log = get_logger(__name__)


@dataclass
class ParsedChunks:
    """Parallel lists, one item per chunk."""

    # ponytail: holds the tokens of the whole collection, about 200 MB for a million words. Parse in
    # batches with the word usage of the first ones if collections outgrow the worker's memory.
    chunks: list[DocumentChunk] = field(default_factory=list)
    langs: list[str] = field(default_factory=list)
    tokens: list[list[Token]] = field(default_factory=list)
    phrases: list[list[Phrase]] = field(default_factory=list)


def handle_terms(session: Session, msg: dict) -> None:
    job_id = str(msg.get("jobId") or msg.get("job_id"))
    collection_id = str(msg.get("collectionId") or msg.get("collection_id"))
    params = msg.get("params", {})

    update_job_status(session, job_id, "RUNNING", progress=0)
    add_job_event(session, job_id, "INFO", "Term extraction started")

    max_terms = int(params.get("max_terms", config.max_terms))
    min_freq = int(params.get("min_freq", config.min_term_freq))
    min_doc_freq = int(params.get("min_doc_freq", config.min_doc_freq))
    min_quality_score = float(params.get("min_term_quality_score", config.min_term_quality_score))
    fuzz_threshold = int(params.get("fuzz_threshold", config.fuzz_threshold))
    method = params.get("method_term_extraction", "both")

    chunks_by_lang = load_chunks_by_lang(session, collection_id)
    if not chunks_by_lang:
        add_job_event(session, job_id, "WARN", "No chunks found for term extraction")
        update_job_status(session, job_id, "RUNNING", progress=100)
        return
    add_job_event(
        session,
        job_id,
        "INFO",
        f"Chunk language split: { {k: len(v) for k, v in chunks_by_lang.items()} }",
    )
    update_job_status(session, job_id, "RUNNING", progress=5)

    parsed = _parse_chunks(session, job_id, chunks_by_lang, fuzz_threshold)
    if parsed is None:
        return
    index = TermIndex(parsed.tokens, parsed.phrases, parsed.langs, load_lexicon().is_word)
    chunk_docs = [str(chunk.document_id) for chunk in parsed.chunks]
    candidates = eligible_terms(index, chunk_docs, min_freq, min_doc_freq)
    scores = score_terms(candidates, _links(index, candidates, parsed), chunk_docs, method, max_terms)
    concepts = _by_label({key: score for key, score in scores.items() if score >= min_quality_score}, candidates)
    add_job_event(
        session,
        job_id,
        "INFO",
        f"After dedup: {len(concepts)} terms of {len(candidates)} candidates "
        f"(method={method}, min_freq={min_freq}, min_doc_freq={min_doc_freq}, min_quality_score={min_quality_score:.2f})",
    )
    if is_job_cancelled(session, job_id):
        return
    update_job_status(session, job_id, "RUNNING", progress=80)

    _replace_concepts(session, collection_id, concepts, parsed)
    add_job_event(session, job_id, "INFO", f"Term extraction complete: {len(concepts)} concepts stored")
    update_job_status(session, job_id, "RUNNING", progress=100)
    log.info("Term extraction complete for collection %s: %d concepts", collection_id, len(concepts))


def load_chunks_by_lang(session: Session, collection_id: str) -> dict[str, list[DocumentChunk]]:
    """Sorted by file name: ids are random, and the same files must give the same taxonomy every time."""
    chunks = (
        session.query(DocumentChunk)
        .join(Document, DocumentChunk.document_id == Document.id)
        .filter(Document.collection_id == collection_id, Document.status == "PARSED")
        .order_by(Document.filename, DocumentChunk.document_id, DocumentChunk.chunk_index)
        .all()
    )
    chunks_by_lang: dict[str, list[DocumentChunk]] = defaultdict(list)
    for chunk in chunks:
        chunks_by_lang[(chunk.lang or config.default_language or "en").lower()[:2]].append(chunk)
    return dict(chunks_by_lang)


def _parse_chunks(
    session: Session, job_id: str, chunks_by_lang: dict[str, list[DocumentChunk]], fuzz_threshold: int
) -> ParsedChunks | None:
    """Tokens and noun phrases of every chunk, None if the job was cancelled meanwhile."""
    out = ParsedChunks()
    total = sum(map(len, chunks_by_lang.values()))
    done = 0
    for lang, chunks in chunks_by_lang.items():
        nlp = load_spacy(lang)
        if nlp is None:
            add_job_event(
                session,
                job_id,
                "WARN",
                f"No spaCy model for '{lang}': terms are cut by stopwords only, expect more noise",
            )
        tokens = []
        for parsed in parse((chunk.text for chunk in chunks), nlp):
            tokens.append(parsed)
            done += 1
            if done % 500 == 0:
                if is_job_cancelled(session, job_id):
                    return None
                update_job_status(session, job_id, "RUNNING", progress=5 + int(65 * done / total))
        usage = word_usage(tokens, lang, fuzz_threshold, lemmatizer(lang))
        for chunk, parsed in zip(chunks, tokens):
            if not is_name_list(parsed):
                out.chunks.append(chunk)
                out.langs.append(lang)
                out.tokens.append(parsed)
                out.phrases.append(noun_phrases(parsed, lang, usage))
    return out


def _links(index: TermIndex, candidates: dict[Key, Term], parsed: ParsedChunks) -> set[tuple[Key, Key]]:
    """(class, member) pairs among the candidates, from their names and from the texts."""
    links = {(wider, key) for key in candidates for wider in index.wider(key) if wider in candidates}

    def find_term(name) -> Key | None:
        key = index.resolve(name.key)
        return key if key in candidates else None

    for tokens, phrases, lang in zip(parsed.tokens, parsed.phrases, parsed.langs):
        for parent, child, _ in linked_terms(tokens, phrases, lang, find_term):
            if (child, parent) not in links:
                links.add((parent, child))
    return links


def _by_label(scores: dict[Key, float], terms: dict[Key, Term]) -> dict[str, tuple[Term, float]]:
    """Terms with the same label are one concept: "datum" and "data" are both written "data"."""
    concepts: dict[str, tuple[Term, float]] = {}
    taken: dict[str, str] = {}
    for key, score in scores.items():
        term = terms[key]
        label = term.label
        if label.lower() in taken:
            concepts[taken[label.lower()]][0].absorb(term)
        else:
            taken[label.lower()] = label
            concepts[label] = (term, score)
    return concepts


def _replace_concepts(
    session: Session, collection_id: str, concepts: dict[str, tuple[Term, float]], parsed: ParsedChunks
) -> None:
    old = select(Concept.id).where(Concept.collection_id == collection_id)
    session.query(ConceptOccurrence).filter(ConceptOccurrence.concept_id.in_(old)).delete(synchronize_session=False)
    session.query(Concept).filter(Concept.collection_id == collection_id).delete(synchronize_session=False)
    occurrences = []
    for label, (term, score) in concepts.items():
        concept_id = uuid.uuid4()
        langs = Counter(parsed.langs[chunk] for chunk, _, _ in term.mentions)
        session.add(
            Concept(
                id=concept_id,
                collection_id=collection_id,
                canonical=label,
                surface_forms=term.spellings,
                lang=langs.most_common(1)[0][0],
                score=round(score, 4),
            )
        )
        occurrences += [
            ConceptOccurrence(id=uuid.uuid4(), concept_id=concept_id, **found)
            for found in pick_occurrences(label, term.mentions, parsed.chunks, config.max_occurrences_per_term)
        ]
    session.flush()
    session.add_all(occurrences)
    session.commit()
