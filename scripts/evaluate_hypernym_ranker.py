#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

import joblib
import numpy as np
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "worker-service"))

from app.pipeline.taxonomy_build.hypernym_ranker_features import vectorize_feature_map  # noqa: E402
from app.pipeline.taxonomy_build.hypernym_training_data import load_training_rows_jsonl  # noqa: E402


def precision_at_k(rows, probs: np.ndarray, k: int) -> float:
    grouped: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for row, prob in zip(rows, probs, strict=True):
        grouped[row.child].append((row.label, float(prob)))
    scores: list[float] = []
    for items in grouped.values():
        top_items = sorted(items, key=lambda item: item[1], reverse=True)[:k]
        if not top_items:
            continue
        scores.append(sum(label for label, _ in top_items) / len(top_items))
    return float(sum(scores) / len(scores)) if scores else 0.0


def mean_reciprocal_rank(rows, probs: np.ndarray) -> float:
    grouped: dict[str, list[tuple[int, float]]] = defaultdict(list)
    for row, prob in zip(rows, probs, strict=True):
        grouped[row.child].append((row.label, float(prob)))
    reciprocal_ranks: list[float] = []
    for items in grouped.values():
        ranked = sorted(items, key=lambda item: item[1], reverse=True)
        for idx, (label, _score) in enumerate(ranked, start=1):
            if label == 1:
                reciprocal_ranks.append(1.0 / idx)
                break
    return float(sum(reciprocal_ranks) / len(reciprocal_ranks)) if reciprocal_ranks else 0.0


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate a trained hypernym ranker on JSONL rows.")
    parser.add_argument("--dataset", default=str(REPO_ROOT / "data" / "datasets" / "hypernym" / "training_rows.jsonl"))
    parser.add_argument("--model", default=str(REPO_ROOT / "data" / "models" / "hypernym_ranker.joblib"))
    args = parser.parse_args()

    rows = [row for row in load_training_rows_jsonl(args.dataset) if row.split != "train"] or load_training_rows_jsonl(args.dataset)
    payload = joblib.load(args.model)
    model = payload["model"] if isinstance(payload, dict) else payload
    feature_names = tuple(payload.get("feature_names") or payload.get("feature_name_") or []) if isinstance(payload, dict) else ()
    x = np.asarray([vectorize_feature_map(row.features, feature_names) for row in rows], dtype=float)
    y = np.asarray([row.label for row in rows], dtype=int)
    probs = model.predict_proba(x)[:, 1] if hasattr(model, "predict_proba") else model.predict(x)
    metrics = {
        "auc": float(roc_auc_score(y, probs)) if len(set(y.tolist())) > 1 else 0.0,
        "pr_auc": float(average_precision_score(y, probs)),
        "precision_at_1": precision_at_k(rows, probs, 1),
        "precision_at_3": precision_at_k(rows, probs, 3),
        "mrr": mean_reciprocal_rank(rows, probs),
        "brier": float(brier_score_loss(y, probs)),
        "rows": int(len(rows)),
    }
    print(json.dumps(metrics, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
