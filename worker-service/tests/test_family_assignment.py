from types import SimpleNamespace

from app.pipeline.taxonomy_build.concept_families import infer_concept_families
from app.pipeline.taxonomy_build.concept_normalization import build_concept_metadata
from app.pipeline.taxonomy_build.family_assignment import build_family_assignments


def test_build_family_assignments_marks_primary_family():
    concepts = [
        SimpleNamespace(canonical="data"),
        SimpleNamespace(canonical="instruction data"),
    ]
    metadata = build_concept_metadata(
        concepts,
        {"data": 6, "instruction data": 4},
        {c.canonical: 0.8 for c in concepts},
    )
    family_map, families, _roots = infer_concept_families(metadata)

    assignments = build_family_assignments(metadata, family_map, families)

    assert assignments["instruction data"][0]["family"] == "data"
    assert assignments["instruction data"][0]["primary"] is True
