from types import SimpleNamespace

from app.pipeline.taxonomy_build.backbone_induction import induce_backbone
from app.pipeline.taxonomy_build.concept_families import infer_concept_families
from app.pipeline.taxonomy_build.concept_normalization import build_concept_metadata


def test_induce_backbone_returns_roots_and_root_edges():
    concepts = [
        SimpleNamespace(canonical="model"),
        SimpleNamespace(canonical="language model"),
        SimpleNamespace(canonical="palm model"),
    ]
    metadata = build_concept_metadata(
        concepts,
        {"model": 8, "language model": 4, "palm model": 3},
        {c.canonical: 0.8 for c in concepts},
    )
    assignments, families, roots = infer_concept_families(metadata)

    backbone = induce_backbone(metadata, assignments, families, roots)

    assert "model" in backbone.roots
    assert backbone.primary_family_by_concept["palm model"] == "model"
    assert any(edge["hypernym"] == "model" and edge["hyponym"] == "language model" for edge in backbone.root_edges)
