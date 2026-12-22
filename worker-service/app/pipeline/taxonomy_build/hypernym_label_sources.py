from __future__ import annotations

import csv
import json
from pathlib import Path

from app.pipeline.taxonomy_build.hypernym_ranker_features import build_ranker_feature_map
from app.pipeline.taxonomy_build.hypernym_training_data import (
    HypernymTrainingRow,
    dedupe_rows,
)


def _read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def load_report_relation_rows(
    report_dir: str | Path,
    *,
    source: str = "local_report",
    positive_weight: float = 0.35,
    reverse_negative_weight: float = 0.20,
) -> list[HypernymTrainingRow]:
    report_path = Path(report_dir)
    relations_path = report_path / "relations.tsv"
    if not relations_path.exists():
        return []
    rows: list[HypernymTrainingRow] = []
    for index, item in enumerate(_read_tsv(relations_path)):
        parent = str(item.get("parent") or "").strip().lower()
        child = str(item.get("child") or "").strip().lower()
        if not parent or not child:
            continue
        base_features = {
            "base_score": float(item.get("score") or 0.0),
            "semantic_similarity": float(item.get("semantic_similarity") or 0.0),
            "lexical_similarity": float(item.get("lexical_similarity") or 0.0),
            "cooccurrence_support": float(item.get("cooccurrence_support") or 0.0),
        }
        method = str(item.get("method") or "local_report").strip().lower()
        rows.append(
            HypernymTrainingRow(
                child=child,
                parent=parent,
                label=1,
                source=source,
                relation_type="accepted_report_edge",
                split="train" if (index % 10) < 8 else "dev",
                weight=positive_weight,
                features=build_ranker_feature_map(parent=parent, child=child, base_features=base_features),
                metadata={"report_dir": str(report_path), "method": method},
            )
        )
        rows.append(
            HypernymTrainingRow(
                child=parent,
                parent=child,
                label=0,
                source=f"{source}_reversed",
                relation_type="reversed_report_edge",
                split="train" if (index % 10) < 8 else "dev",
                weight=reverse_negative_weight,
                features=build_ranker_feature_map(parent=child, child=parent, base_features=base_features),
                metadata={"report_dir": str(report_path), "method": method},
            )
        )
    return dedupe_rows(rows)


def merge_label_rows(*groups: list[HypernymTrainingRow]) -> list[HypernymTrainingRow]:
    merged: list[HypernymTrainingRow] = []
    for group in groups:
        merged.extend(group)
    return dedupe_rows(merged)


def load_llm_label_rows(
    path: str | Path,
    *,
    default_weight: float = 0.25,
) -> list[HypernymTrainingRow]:
    rows: list[HypernymTrainingRow] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for index, raw in enumerate(handle):
            raw = raw.strip()
            if not raw:
                continue
            item = json.loads(raw)
            parent = str(item.get("parent") or "").strip().lower()
            child = str(item.get("child") or "").strip().lower()
            if not parent or not child:
                continue
            label = int(item.get("label", 0))
            base_features = item.get("features") or {}
            rows.append(
                HypernymTrainingRow(
                    child=child,
                    parent=parent,
                    label=label,
                    source=str(item.get("source") or "llm_labels"),
                    relation_type=str(item.get("relation_type") or ("hypernym" if label else "non_hypernym")),
                    split=str(item.get("split") or ("train" if (index % 10) < 8 else "dev")),
                    weight=float(item.get("weight") or default_weight),
                    features=build_ranker_feature_map(parent=parent, child=child, base_features=base_features),
                    metadata={"origin": "llm_label_import"},
                )
            )
    return dedupe_rows(rows)
