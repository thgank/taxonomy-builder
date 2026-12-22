from __future__ import annotations

import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from research.datasets.schema import ResearchDocument, write_jsonl, write_label_distribution


def load_arxiv_subset(
    metadata_path: str | Path,
    *,
    categories: Iterable[str],
    docs_per_category: int | None = None,
    random_state: int = 42,
    text_fields: tuple[str, ...] = ("title", "abstract"),
    label_field: str = "categories",
) -> list[ResearchDocument]:
    wanted = tuple(categories)
    if not wanted:
        raise ValueError("categories must not be empty")
    buckets: dict[str, list[ResearchDocument]] = defaultdict(list)
    for row in _iter_arxiv_rows(Path(metadata_path)):
        labels = _parse_categories(row.get(label_field, ""))
        primary = next((label for label in wanted if label in labels), None)
        if primary is None:
            continue
        title = str(row.get("title", "")).strip()
        text = "\n\n".join(str(row.get(field, "")).strip() for field in text_fields if row.get(field))
        if not text.strip():
            continue
        buckets[primary].append(
            ResearchDocument(
                doc_id=str(row.get("id") or f"arxiv-{primary}-{len(buckets[primary])}"),
                title=title,
                text=text,
                label=primary,
                labels=labels,
                source="arxiv",
            )
        )
    rng = random.Random(random_state)
    docs: list[ResearchDocument] = []
    for label in wanted:
        items = list(buckets.get(label, ()))
        rng.shuffle(items)
        docs.extend(items[:docs_per_category] if docs_per_category else items)
    return docs


def export_arxiv_subset(output_path: str | Path, **kwargs) -> list[ResearchDocument]:
    docs = load_arxiv_subset(**kwargs)
    write_jsonl(output_path, docs)
    write_label_distribution(Path(output_path).with_suffix(".labels.csv"), docs)
    return docs


def _iter_arxiv_rows(path: Path):
    with path.open("r", encoding="utf-8") as fh:
        first = fh.read(1)
        fh.seek(0)
        if first == "[":
            yield from json.load(fh)
            return
        for raw in fh:
            if raw.strip():
                yield json.loads(raw)


def _parse_categories(raw: object) -> tuple[str, ...]:
    if isinstance(raw, list):
        return tuple(str(item).strip() for item in raw if str(item).strip())
    return tuple(part.strip() for part in str(raw).replace(",", " ").split() if part.strip())

