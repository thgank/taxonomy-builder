from types import SimpleNamespace

from app.pipeline.taxonomy_build.concept_normalization import (
    alias_groups,
    build_concept_metadata,
    canonical_tokens,
    normalize_concept_label,
)


def test_concept_normalization_builds_metadata_and_alias_groups():
    concepts = [
        SimpleNamespace(canonical="Preference Data"),
        SimpleNamespace(canonical="preference datas"),
        SimpleNamespace(canonical="Prompt"),
    ]
    metadata = build_concept_metadata(
        concepts,
        {"Preference Data": 3, "preference datas": 2, "Prompt": 5},
        {"Preference Data": 0.8, "preference datas": 0.7, "Prompt": 0.9},
    )

    assert canonical_tokens("Preference Data") == ("preference", "data")
    assert normalize_concept_label("preference datas") == "preference data"
    assert metadata["Prompt"].head == "prompt"
    groups = alias_groups(metadata)
    assert set(groups["preference data"]) == {"Preference Data", "preference datas"}
