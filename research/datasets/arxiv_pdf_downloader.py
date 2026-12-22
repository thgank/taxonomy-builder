from __future__ import annotations

import argparse
import csv
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass
from pathlib import Path


DEFAULT_CATEGORIES = (
    "cs.CL",
    "cs.LG",
    "cs.AI",
    "cs.CV",
    "cs.IR",
    "stat.ML",
    "cs.RO",
    "cs.NE",
    "cs.HC",
    "cs.CR",
)

ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


@dataclass(frozen=True)
class ArxivPdfRecord:
    arxiv_id: str
    category: str
    title: str
    abstract: str
    pdf_url: str
    pdf_path: str
    source_url: str


def build_arxiv_pdf_corpus(
    *,
    output_dir: str | Path,
    categories: tuple[str, ...] = DEFAULT_CATEGORIES,
    per_category: int = 200,
    page_size: int = 100,
    api_delay_sec: float = 3.0,
    download_delay_sec: float = 0.5,
    timeout_sec: float = 60.0,
    user_agent: str = "taxonomy-research/0.1",
) -> list[ArxivPdfRecord]:
    output_dir = Path(output_dir)
    pdf_dir = output_dir / "pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    existing = _read_manifest(output_dir / "manifest.jsonl")
    by_id = {record.arxiv_id: record for record in existing}
    records = list(existing)
    for category in categories:
        current = [record for record in records if record.category == category]
        start = 0
        while len(current) < per_category:
            entries = fetch_arxiv_entries(
                category,
                start=start,
                max_results=page_size,
                timeout_sec=timeout_sec,
                user_agent=user_agent,
            )
            if not entries:
                break
            for entry in entries:
                arxiv_id = entry["arxiv_id"]
                if arxiv_id in by_id:
                    continue
                pdf_url = entry["pdf_url"]
                pdf_path = pdf_dir / category.replace(".", "_") / f"{_safe_id(arxiv_id)}.pdf"
                if not pdf_path.exists():
                    download_pdf(
                        pdf_url,
                        pdf_path,
                        timeout_sec=timeout_sec,
                        user_agent=user_agent,
                    )
                    time.sleep(download_delay_sec)
                record = ArxivPdfRecord(
                    arxiv_id=arxiv_id,
                    category=category,
                    title=entry["title"],
                    abstract=entry["abstract"],
                    pdf_url=pdf_url,
                    pdf_path=str(pdf_path.relative_to(output_dir)),
                    source_url=entry["source_url"],
                )
                records.append(record)
                by_id[arxiv_id] = record
                current.append(record)
                _write_manifest(output_dir, records)
                if len(current) >= per_category:
                    break
            start += page_size
            time.sleep(api_delay_sec)
    _write_manifest(output_dir, records)
    return records


def fetch_arxiv_entries(
    category: str,
    *,
    start: int,
    max_results: int,
    timeout_sec: float,
    user_agent: str,
    retries: int = 4,
) -> list[dict[str, str]]:
    params = urllib.parse.urlencode(
        {
            "search_query": f"cat:{category}",
            "start": start,
            "max_results": max_results,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
        }
    )
    url = f"https://export.arxiv.org/api/query?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                payload = resp.read()
            break
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = exc
            time.sleep(5.0 * (attempt + 1))
    else:
        raise RuntimeError(f"Failed to fetch arXiv API page after {retries} attempts: {url}") from last_error
    root = ET.fromstring(payload)
    entries: list[dict[str, str]] = []
    for entry in root.findall("atom:entry", ATOM_NS):
        arxiv_url = _text(entry.find("atom:id", ATOM_NS))
        arxiv_id = arxiv_url.rstrip("/").split("/")[-1]
        pdf_url = _pdf_url(entry)
        if not arxiv_id or not pdf_url:
            continue
        entries.append(
            {
                "arxiv_id": arxiv_id,
                "title": _normalize_space(_text(entry.find("atom:title", ATOM_NS))),
                "abstract": _normalize_space(_text(entry.find("atom:summary", ATOM_NS))),
                "pdf_url": pdf_url,
                "source_url": arxiv_url,
            }
        )
    return entries


def download_pdf(
    url: str,
    output_path: str | Path,
    *,
    timeout_sec: float,
    user_agent: str,
    retries: int = 3,
) -> None:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    last_error: Exception | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": user_agent})
            with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
                data = resp.read()
            if not data.startswith(b"%PDF"):
                raise ValueError(f"Downloaded payload is not a PDF: {url}")
            output_path.write_bytes(data)
            return
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last_error = exc
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"Failed to download PDF after {retries} attempts: {url}") from last_error


def write_csv_manifest(output_dir: str | Path, records: list[ArxivPdfRecord]) -> None:
    output_dir = Path(output_dir)
    path = output_dir / "manifest.csv"
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(asdict(records[0]).keys()) if records else ["arxiv_id"])
        writer.writeheader()
        for record in records:
            writer.writerow(asdict(record))


def _pdf_url(entry: ET.Element) -> str:
    for link in entry.findall("atom:link", ATOM_NS):
        if link.attrib.get("title") == "pdf" or link.attrib.get("type") == "application/pdf":
            return link.attrib.get("href", "")
    return ""


def _text(element: ET.Element | None) -> str:
    return "" if element is None or element.text is None else element.text


def _normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _safe_id(arxiv_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", arxiv_id)


def _read_manifest(path: Path) -> list[ArxivPdfRecord]:
    if not path.exists():
        return []
    records = []
    with path.open("r", encoding="utf-8") as fh:
        for raw in fh:
            if raw.strip():
                records.append(ArxivPdfRecord(**json.loads(raw)))
    return records


def _write_manifest(output_dir: Path, records: list[ArxivPdfRecord]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = output_dir / "manifest.jsonl"
    with manifest.open("w", encoding="utf-8") as fh:
        for record in records:
            fh.write(json.dumps(asdict(record), ensure_ascii=False, sort_keys=True) + "\n")
    if records:
        write_csv_manifest(output_dir, records)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Download balanced arXiv PDF corpus")
    parser.add_argument("--output-dir", default="data/research/arxiv_pdf_10x200")
    parser.add_argument("--categories", nargs="*", default=list(DEFAULT_CATEGORIES))
    parser.add_argument("--per-category", type=int, default=200)
    parser.add_argument("--page-size", type=int, default=100)
    parser.add_argument("--api-delay-sec", type=float, default=3.0)
    parser.add_argument("--download-delay-sec", type=float, default=0.5)
    parser.add_argument("--timeout-sec", type=float, default=60.0)
    args = parser.parse_args(argv)
    records = build_arxiv_pdf_corpus(
        output_dir=args.output_dir,
        categories=tuple(args.categories),
        per_category=args.per_category,
        page_size=args.page_size,
        api_delay_sec=args.api_delay_sec,
        download_delay_sec=args.download_delay_sec,
        timeout_sec=args.timeout_sec,
    )
    print(f"Downloaded/manifested records: {len(records)}")
    print(f"Output: {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
