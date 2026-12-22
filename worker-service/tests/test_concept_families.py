from types import SimpleNamespace

from app.pipeline.taxonomy_build.concept_families import infer_concept_families
from app.pipeline.taxonomy_build.concept_normalization import build_concept_metadata


def test_infer_concept_families_groups_controlled_heads():
    concepts = [
        SimpleNamespace(canonical="model"),
        SimpleNamespace(canonical="palm model"),
        SimpleNamespace(canonical="preference model"),
        SimpleNamespace(canonical="instruction data"),
    ]
    metadata = build_concept_metadata(
        concepts,
        {"model": 7, "palm model": 3, "preference model": 3, "instruction data": 3},
        {c.canonical: 0.8 for c in concepts},
    )

    assignments, families, roots = infer_concept_families(metadata)

    assert assignments["palm model"][0] == "model"
    assert "model" in families
    assert roots["model"] == "model"
    assert assignments["instruction data"][0] == "data"
