import os
from pathlib import Path

from app import config as config_module
from app.pipeline.taxonomy_build_settings import load_build_settings


def test_default_storage_path_points_to_repo_root_uploads():
    storage_path = Path(config_module._default_storage_path())

    assert storage_path.is_absolute()
    assert storage_path == config_module.REPO_ROOT / "data" / "uploads"


def test_load_env_file_sets_missing_values_and_preserves_existing(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "\n".join(
            [
                "# local settings",
                "MISSING_VALUE=from-file",
                "EXISTING_VALUE=from-file",
                "QUOTED_VALUE=\"hello world\"",
                "BROKEN_LINE",
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.delenv("MISSING_VALUE", raising=False)
    monkeypatch.delenv("QUOTED_VALUE", raising=False)
    monkeypatch.setenv("EXISTING_VALUE", "from-env")

    config_module._load_env_file(env_file)

    assert os.environ["MISSING_VALUE"] == "from-file"
    assert os.environ["EXISTING_VALUE"] == "from-env"
    assert os.environ["QUOTED_VALUE"] == "hello world"


def test_hypernym_ranker_config_defaults_exist():
    assert isinstance(config_module.config.enable_hypernym_ranker, bool)
    assert config_module.config.hypernym_ranker_model_path
    assert config_module.config.hypernym_ranker_min_score > 0.0


def test_stage_c_llm_planner_config_defaults_are_bounded():
    assert config_module.config.stage_c_llm_planner_timeout_seconds >= config_module.config.llm_timeout_seconds
    assert config_module.config.stage_c_llm_planner_terms_per_request > 0
    assert config_module.config.stage_c_llm_planner_components_per_request > 0
    assert config_module.config.stage_c_llm_planner_existing_edges_per_request >= 0
    assert config_module.config.stage_c_llm_planner_max_batches > 0


def test_load_build_settings_accepts_stage_c_llm_planner_overrides():
    settings = load_build_settings(
        {
            "stage_c_llm_planner_timeout_seconds": 150,
            "stage_c_llm_planner_terms_per_request": 12,
            "stage_c_llm_planner_components_per_request": 4,
            "stage_c_llm_planner_existing_edges_per_request": 20,
            "stage_c_llm_planner_max_batches": 5,
        },
        concept_count=20,
    )

    assert settings.stage_c_llm_planner_timeout_seconds == 150
    assert settings.stage_c_llm_planner_terms_per_request == 12
    assert settings.stage_c_llm_planner_components_per_request == 4
    assert settings.stage_c_llm_planner_existing_edges_per_request == 20
    assert settings.stage_c_llm_planner_max_batches == 5


def test_load_build_settings_accepts_synthetic_parent_overrides():
    settings = load_build_settings(
        {
            "synthetic_parent_induction_enabled": True,
            "synthetic_parent_min_children": 3,
            "synthetic_parent_max_parents": 6,
            "synthetic_parent_max_children_per_parent": 5,
            "synthetic_parent_min_child_score": 0.55,
            "synthetic_parent_docfreq_score_floor": 0.31,
            "synthetic_parent_docfreq_min_child_df": 7,
            "synthetic_parent_global_root_enabled": False,
            "synthetic_parent_global_root_label": "language model concept",
            "synthetic_parent_attach_existing_roots": False,
            "synthetic_parent_max_existing_roots": 2,
        },
        concept_count=20,
    )

    assert settings.synthetic_parent_induction_enabled is True
    assert settings.synthetic_parent_min_children == 3
    assert settings.synthetic_parent_max_parents == 6
    assert settings.synthetic_parent_max_children_per_parent == 5
    assert settings.synthetic_parent_min_child_score == 0.55
    assert settings.synthetic_parent_docfreq_score_floor == 0.31
    assert settings.synthetic_parent_docfreq_min_child_df == 7
    assert settings.synthetic_parent_global_root_enabled is False
    assert settings.synthetic_parent_global_root_label == "language model concept"
    assert settings.synthetic_parent_attach_existing_roots is False
    assert settings.synthetic_parent_max_existing_roots == 2
