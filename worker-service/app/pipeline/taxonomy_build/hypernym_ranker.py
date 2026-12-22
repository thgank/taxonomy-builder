from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.pipeline.taxonomy_build.hypernym_ranker_features import (
    DEFAULT_HYPERNYM_RANKER_FEATURES,
    build_ranker_feature_map,
    vectorize_feature_map,
)


@dataclass(frozen=True)
class HypernymRankerBundle:
    model: Any
    feature_names: tuple[str, ...]
    metadata: dict[str, Any]


class HypernymRanker:
    def __init__(self, bundle: HypernymRankerBundle) -> None:
        self.bundle = bundle

    @property
    def metadata(self) -> dict[str, Any]:
        return self.bundle.metadata

    @property
    def feature_names(self) -> tuple[str, ...]:
        return self.bundle.feature_names or DEFAULT_HYPERNYM_RANKER_FEATURES

    def score(
        self,
        *,
        child: str,
        parent: str,
        features: dict[str, float | int | str] | None = None,
    ) -> float:
        feature_map = build_ranker_feature_map(parent=parent, child=child, base_features=features)
        vector = [vectorize_feature_map(feature_map, self.feature_names)]
        model = self.bundle.model
        if hasattr(model, "predict_proba"):
            proba = model.predict_proba(vector)
            if proba is not None and len(proba) > 0:
                return float(proba[0][-1])
        pred = model.predict(vector)
        if pred is not None and len(pred) > 0:
            return float(pred[0])
        return 0.0
