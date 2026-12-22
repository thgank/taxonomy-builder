from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class MethodResult:
    method: str
    document_ids: list[str]
    predictions: list[str]
    labels: list[str]
    topics: dict[str, list[str]] = field(default_factory=dict)
    topic_frequencies: dict[str, int] = field(default_factory=dict)
    embeddings_path: str | None = None
    artifacts: dict[str, Any] = field(default_factory=dict)

    def save(self, output_dir: str | Path) -> None:
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "result.json").write_text(
            json.dumps(asdict(self), ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )


def topic_frequencies(predictions: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for pred in predictions:
        out[pred] = out.get(pred, 0) + 1
    return out

