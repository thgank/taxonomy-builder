from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class DatasetConfig:
    name: str
    path: str | None = None
    corpus_dir: str | None = None
    categories: tuple[str, ...] = ()
    docs_per_category: int | None = None
    random_state: int = 42
    text_fields: tuple[str, ...] = ("title", "abstract")
    label_field: str = "categories"
    max_pages: int | None = 8
    max_docs: int | None = None
    min_chars: int = 900
    max_chars: int = 5000


@dataclass(frozen=True)
class MethodConfig:
    enabled: tuple[str, ...] = ("lda", "agglomerative", "service")
    num_topics: int | None = None
    max_features: int = 5000
    embedding_backend: str = "tfidf_svd"
    embedding_dim: int = 64
    service_enabled: bool = False
    service_params: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PlotConfig:
    enabled: bool = True
    projection: str = "pca"
    max_points: int = 2000


@dataclass(frozen=True)
class ExperimentConfig:
    run_id: str
    output_dir: str
    dataset: DatasetConfig
    methods: MethodConfig = field(default_factory=MethodConfig)
    plots: PlotConfig = field(default_factory=PlotConfig)


def load_config(path: str | Path) -> ExperimentConfig:
    raw = _read_mapping(Path(path))
    dataset = DatasetConfig(**raw["dataset"])
    methods = MethodConfig(**raw.get("methods", {}))
    plots = PlotConfig(**raw.get("plots", {}))
    return ExperimentConfig(
        run_id=str(raw["run_id"]),
        output_dir=str(raw.get("output_dir", f"reports/research_runs/{raw['run_id']}")),
        dataset=dataset,
        methods=methods,
        plots=plots,
    )


def _read_mapping(path: Path) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".json":
        return json.loads(text)
    try:
        import yaml
    except ImportError as exc:  # pragma: no cover - depends on optional env
        raise RuntimeError("YAML config requires PyYAML; use JSON config instead") from exc
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError(f"Config must be a mapping: {path}")
    return data
