from __future__ import annotations

from pathlib import Path

from app.config import REPO_ROOT
from app.pipeline.taxonomy_build.hypernym_ranker import (
    HypernymRanker,
    HypernymRankerBundle,
)
from app.pipeline.taxonomy_build.hypernym_ranker_features import (
    DEFAULT_HYPERNYM_RANKER_FEATURES,
)


def load_hypernym_ranker(model_path: str | Path) -> HypernymRanker | None:
    path = REPO_ROOT / model_path  # where the training script saves it; an absolute path stays as it is
    if not path.exists():
        return None
    try:
        import joblib

        payload = joblib.load(path)
    except Exception:
        return None
    model = payload.get("model") if isinstance(payload, dict) else payload
    if model is None:
        return None
    feature_names = tuple(payload.get("feature_names") or payload.get("feature_name_") or DEFAULT_HYPERNYM_RANKER_FEATURES) if isinstance(payload, dict) else DEFAULT_HYPERNYM_RANKER_FEATURES
    metadata = dict(payload.get("metadata") or {}) if isinstance(payload, dict) else {}
    return HypernymRanker(
        HypernymRankerBundle(
            model=model,
            feature_names=feature_names,
            metadata=metadata,
        )
    )
