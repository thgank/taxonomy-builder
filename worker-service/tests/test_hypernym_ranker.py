import importlib.util
from pathlib import Path

from app.pipeline.taxonomy_build.hypernym_ranker import (
    HypernymRanker,
    HypernymRankerBundle,
)
from app.pipeline.taxonomy_build.hypernym_ranker_features import (
    build_pair_lexical_features,
    build_ranker_feature_map,
)
from app.pipeline.taxonomy_build.hypernym_training_data import HypernymTrainingRow


class _ProbaModel:
    def predict_proba(self, rows):
        assert rows and rows[0]
        return [[0.12, 0.88]]


def test_build_pair_lexical_features_exposes_specificity_signals():
    features = build_pair_lexical_features("model", "palm model")

    assert features["pair_parent_subset_of_child"] == 1.0
    assert features["pair_parent_single_token"] == 1.0
    assert features["pair_same_head"] == 1.0


def test_hypernym_ranker_scores_from_merged_feature_map():
    ranker = HypernymRanker(
        HypernymRankerBundle(
            model=_ProbaModel(),
            feature_names=("base_score", "pair_parent_subset_of_child", "pair_same_head"),
            metadata={"model_name": "dummy"},
        )
    )

    score = ranker.score(
        child="palm model",
        parent="model",
        features=build_ranker_feature_map(
            parent="model",
            child="palm model",
            base_features={"base_score": 0.72},
        ),
    )

    assert score == 0.88
    assert ranker.metadata["model_name"] == "dummy"


def test_train_hypernym_ranker_smoke():
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / "train_hypernym_ranker.py"
    spec = importlib.util.spec_from_file_location("train_hypernym_ranker", script_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    rows = [
        HypernymTrainingRow(
            child="palm model",
            parent="model",
            label=1,
            source="test",
            relation_type="hypernym",
            split="train",
            weight=1.0,
            features=build_ranker_feature_map(parent="model", child="palm model", base_features={"base_score": 0.9}),
        ),
        HypernymTrainingRow(
            child="reward model",
            parent="model",
            label=1,
            source="test",
            relation_type="hypernym",
            split="train",
            weight=1.0,
            features=build_ranker_feature_map(parent="model", child="reward model", base_features={"base_score": 0.88}),
        ),
        HypernymTrainingRow(
            child="model",
            parent="reward model",
            label=0,
            source="test",
            relation_type="reverse",
            split="train",
            weight=1.0,
            features=build_ranker_feature_map(parent="reward model", child="model", base_features={"base_score": 0.18}),
        ),
        HypernymTrainingRow(
            child="rlhf",
            parent="turing test",
            label=0,
            source="test",
            relation_type="non_hypernym",
            split="train",
            weight=1.0,
            features=build_ranker_feature_map(parent="turing test", child="rlhf", base_features={"base_score": 0.1}),
        ),
        HypernymTrainingRow(
            child="model",
            parent="palm model",
            label=0,
            source="test",
            relation_type="reverse",
            split="dev",
            weight=1.0,
            features=build_ranker_feature_map(parent="palm model", child="model", base_features={"base_score": 0.2}),
        ),
        HypernymTrainingRow(
            child="preference data",
            parent="data",
            label=1,
            source="test",
            relation_type="hypernym",
            split="dev",
            weight=1.0,
            features=build_ranker_feature_map(parent="data", child="preference data", base_features={"base_score": 0.86}),
        ),
    ]

    artifact, metrics = module.train_ranker(rows)

    assert artifact["feature_names"]
    assert metrics["train_rows"] >= 1
    assert metrics["eval_rows"] >= 1
