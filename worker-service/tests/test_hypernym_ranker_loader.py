from pathlib import Path

import joblib
import numpy as np
from sklearn.linear_model import LogisticRegression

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
