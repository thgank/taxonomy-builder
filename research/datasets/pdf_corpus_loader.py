from __future__ import annotations

import json
from pathlib import Path

from research.datasets.arxiv_pdf_downloader import ArxivPdfRecord
from research.datasets.schema import ResearchDocument, write_jsonl, write_label_distribution


def load_pdf_corpus(
    corpus_dir: str | Path,
    *,
    max_pages: int | None = 8,
    max_docs: int | None = None,
) -> list[ResearchDocument]:
    corpus_dir = Path(corpus_dir)
    records = _read_manifest(corpus_dir / "manifest.jsonl")
    docs: list[ResearchDocument] = []
    for record in records[:max_docs]:
        pdf_path = corpus_dir / record.pdf_path
        text = extract_pdf_text(pdf_path, max_pages=max_pages)
        if not text.strip():
            continue
        docs.append(
            ResearchDocument(
                doc_id=record.arxiv_id,
                title=record.title,
                text=text,
                label=record.category,
                labels=(record.category,),
                source="arxiv_pdf",
            )
        )
    return docs


def export_pdf_corpus_jsonl(
    corpus_dir: str | Path,
    output_path: str | Path,
    *,
    max_pages: int | None = 8,
    max_docs: int | None = None,
) -> list[ResearchDocument]:
    docs = load_pdf_corpus(corpus_dir, max_pages=max_pages, max_docs=max_docs)
    write_jsonl(output_path, docs)
    write_label_distribution(Path(output_path).with_suffix(".labels.csv"), docs)
    return docs


def extract_pdf_text(path: str | Path, *, max_pages: int | None = 8) -> str:
    from pdfminer.high_level import extract_text

    page_numbers = None if max_pages is None else list(range(max_pages))
    return extract_text(str(path), page_numbers=page_numbers) or ""


def _read_manifest(path: Path) -> list[ArxivPdfRecord]:
    records: list[ArxivPdfRecord] = []
    with path.open("r", encoding="utf-8") as fh:
        for raw in fh:
            if raw.strip():
                records.append(ArxivPdfRecord(**json.loads(raw)))
    return records
