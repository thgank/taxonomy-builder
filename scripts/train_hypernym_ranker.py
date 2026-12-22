#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "worker-service"))

from app.pipeline.taxonomy_build.hypernym_ranker_features import (  # noqa: E402
    DEFAULT_HYPERNYM_RANKER_FEATURES,
    vectorize_feature_map,
)
from app.pipeline.taxonomy_build.hypernym_training_data import (  # noqa: E402
    HypernymTrainingRow,
    load_training_rows_jsonl,
)


def split_rows(rows: list[HypernymTrainingRow]) -> tuple[list[HypernymTrainingRow], list[HypernymTrainingRow]]:
    train_rows = [row for row in rows if row.split == "train"]
    eval_rows = [row for row in rows if row.split != "train"]
    if not eval_rows:
        eval_rows = train_rows[-max(1, len(train_rows) // 5) :]
        train_rows = train_rows[: len(train_rows) - len(eval_rows)]
    return train_rows, eval_rows


def to_matrix(rows: list[HypernymTrainingRow], feature_names: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    x = np.asarray([vectorize_feature_map(row.features, feature_names) for row in rows], dtype=float)
    y = np.asarray([row.label for row in rows], dtype=int)
    w = np.asarray([row.weight for row in rows], dtype=float)
    return x, y, w


def train_ranker(rows: list[HypernymTrainingRow], *, feature_names: tuple[str, ...] = DEFAULT_HYPERNYM_RANKER_FEATURES) -> tuple[dict, dict]:
    train_rows, eval_rows = split_rows(rows)
    if not train_rows or not eval_rows:
        raise ValueError("Need both train and eval rows to train the hypernym ranker")
    x_train, y_train, w_train = to_matrix(train_rows, feature_names)
    x_eval, y_eval, _w_eval = to_matrix(eval_rows, feature_names)
    model = LogisticRegression(max_iter=2000, class_weight="balanced", random_state=42)
    class_counts = [int((y_train == label).sum()) for label in sorted(set(y_train.tolist()))]
    cv_folds = max(2, min(3, min(class_counts))) if len(class_counts) > 1 else 2
    calibrated = CalibratedClassifierCV(model, method="sigmoid", cv=cv_folds)
    calibrated.fit(x_train, y_train, sample_weight=w_train)
    probs = calibrated.predict_proba(x_eval)[:, 1]
    coef_summary = {"positive": [], "negative": []}
    calibrated_items = getattr(calibrated, "calibrated_classifiers_", [])
    if calibrated_items:
        estimator = getattr(calibrated_items[0], "estimator", None)
        coefs = getattr(estimator, "coef_", None)
        if coefs is not None and len(coefs) > 0:
            weights = list(zip(feature_names, coefs[0].tolist(), strict=True))
            coef_summary = {
                "positive": [
                    {"feature": name, "weight": round(weight, 6)}
                    for name, weight in sorted(weights, key=lambda item: item[1], reverse=True)[:10]
                ],
                "negative": [
                    {"feature": name, "weight": round(weight, 6)}
                    for name, weight in sorted(weights, key=lambda item: item[1])[:10]
                ],
            }
    metrics = {
        "auc": float(roc_auc_score(y_eval, probs)) if len(set(y_eval.tolist())) > 1 else 0.0,
        "pr_auc": float(average_precision_score(y_eval, probs)),
        "eval_rows": int(len(eval_rows)),
        "train_rows": int(len(train_rows)),
        "positives_train": int((y_train == 1).sum()),
        "negatives_train": int((y_train == 0).sum()),
        "positives_eval": int((y_eval == 1).sum()),
        "negatives_eval": int((y_eval == 0).sum()),
    }
    artifact = {
        "model": calibrated,
        "feature_names": list(feature_names),
        "metadata": {
            "model_name": "logistic_calibrated",
            "trained_at": datetime.now(timezone.utc).isoformat(),
            "metrics": metrics,
            "coefficient_summary": coef_summary,
        },
    }
    return artifact, metrics


def main() -> int:
    parser = argparse.ArgumentParser(description="Train a learned hypernym ranker from JSONL training rows.")
    parser.add_argument("--dataset", default=str(REPO_ROOT / "data" / "datasets" / "hypernym" / "training_rows.jsonl"))
    parser.add_argument("--output", default=str(REPO_ROOT / "data" / "models" / "hypernym_ranker.joblib"))
    args = parser.parse_args()

    rows = load_training_rows_jsonl(args.dataset)
    artifact, metrics = train_ranker(rows)
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, output_path)
    print(json.dumps(metrics, indent=2))
    print(f"Saved model: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
