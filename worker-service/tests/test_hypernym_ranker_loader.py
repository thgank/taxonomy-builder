from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression

from app.pipeline.taxonomy_build import build_context, hypernym_ranker_loader
from app.pipeline.taxonomy_build.hypernym_ranker_loader import load_hypernym_ranker


def test_load_hypernym_ranker_returns_runtime_wrapper(tmp_path):
    model = LogisticRegression(max_iter=200).fit(
        np.asarray([[0.0, 0.0], [1.0, 1.0]], dtype=float),
        np.asarray([0, 1], dtype=int),
    )
    model_path = tmp_path / "hypernym_ranker.joblib"
    joblib.dump(
        {
            "model": model,
            "feature_names": ["base_score", "pair_parent_subset_of_child"],
            "metadata": {"model_name": "logreg"},
        },
        model_path,
    )

    ranker = load_hypernym_ranker(model_path)

    assert ranker is not None
    score = ranker.score(
        child="palm model",
        parent="model",
        features={"base_score": 0.9},
    )
    assert 0.0 <= score <= 1.0
    assert ranker.metadata["model_name"] == "logreg"


def test_relative_model_path_starts_at_the_repository_root(monkeypatch, tmp_path):
    # The worker runs in worker-service, the training scripts save models under the root.
    (tmp_path / "data").mkdir()
    joblib.dump({"model": {"weights": 1}}, tmp_path / "data" / "ranker.joblib")
    for module in (hypernym_ranker_loader, build_context):
        monkeypatch.setattr(module, "REPO_ROOT", tmp_path)

    assert load_hypernym_ranker("./data/ranker.joblib") is not None
    assert build_context._load_edge_ranker("data/ranker.joblib") == {"model": {"weights": 1}}
    assert build_context._load_edge_ranker("data/none.joblib") is None
