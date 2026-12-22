from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


@dataclass(frozen=True)
class ResearchDocument:
    doc_id: str
    text: str
    title: str = ""
    label: str = ""
    labels: tuple[str, ...] = ()
    source: str = ""

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("ResearchDocument.text must not be empty")
        if self.label and self.label not in self.labels:
            object.__setattr__(self, "labels", (self.label, *tuple(self.labels)))
        if not self.label and self.labels:
            object.__setattr__(self, "label", self.labels[0])


def write_jsonl(path: str | Path, docs: Iterable[ResearchDocument]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for doc in docs:
            row = asdict(doc)
            row["labels"] = list(doc.labels)
            fh.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def read_jsonl(path: str | Path) -> list[ResearchDocument]:
    docs: list[ResearchDocument] = []
    with Path(path).open("r", encoding="utf-8") as fh:
        for line_no, raw in enumerate(fh, start=1):
            if not raw.strip():
                continue
            row = json.loads(raw)
            try:
                docs.append(
                    ResearchDocument(
                        doc_id=str(row["doc_id"]),
                        text=str(row["text"]),
                        title=str(row.get("title", "")),
                        label=str(row.get("label", "")),
                        labels=tuple(str(x) for x in row.get("labels", ()) if x),
                        source=str(row.get("source", "")),
                    )
                )
            except KeyError as exc:
                raise ValueError(f"Missing required field at {path}:{line_no}: {exc}") from exc
    return docs


def label_distribution(docs: Iterable[ResearchDocument]) -> Counter[str]:
    return Counter(doc.label or "unknown" for doc in docs)


def write_label_distribution(path: str | Path, docs: Iterable[ResearchDocument]) -> None:
    counts = label_distribution(docs)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["label", "count"])
        writer.writeheader()
        for label, count in sorted(counts.items()):
            writer.writerow({"label": label, "count": count})

