from __future__ import annotations

import random
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from research.datasets.schema import ResearchDocument, write_jsonl, write_label_distribution


def load_newsgroups_subset(
    *,
    categories: Iterable[str],
    docs_per_category: int | None = None,
    random_state: int = 42,
    remove: tuple[str, ...] = ("headers", "footers", "quotes"),
) -> list[ResearchDocument]:
    try:
        from sklearn.datasets import fetch_20newsgroups
    except ImportError as exc:  # pragma: no cover - scikit-learn is expected in this repo
        raise RuntimeError("20 Newsgroups loader requires scikit-learn") from exc
    categories = tuple(categories)
    dataset = fetch_20newsgroups(
        subset="all",
        categories=list(categories) if categories else None,
        remove=remove,
    )
    buckets: dict[str, list[ResearchDocument]] = defaultdict(list)
    for idx, text in enumerate(dataset.data):
        label = dataset.target_names[int(dataset.target[idx])]
        if not text.strip():
            continue
        buckets[label].append(
            ResearchDocument(
                doc_id=f"20ng-{idx}",
                title="",
                text=text,
                label=label,
                labels=(label,),
                source="20_newsgroups",
            )
        )
    rng = random.Random(random_state)
    docs: list[ResearchDocument] = []
    selected = categories or tuple(dataset.target_names)
    for label in selected:
        items = list(buckets.get(label, ()))
        rng.shuffle(items)
        docs.extend(items[:docs_per_category] if docs_per_category else items)
    return docs


def export_newsgroups_subset(output_path: str | Path, **kwargs) -> list[ResearchDocument]:
    docs = load_newsgroups_subset(**kwargs)
    write_jsonl(output_path, docs)
    write_label_distribution(Path(output_path).with_suffix(".labels.csv"), docs)
    return docs
