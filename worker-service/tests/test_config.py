import os
from pathlib import Path

from app import config as config_module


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


def test_documented_settings_exist():
    """Every name in .env.example is read by a service or by Docker Compose."""
    root = config_module.REPO_ROOT
    names = {
        line.split("=")[0] for line in (root / ".env.example").read_text(encoding="utf-8").splitlines() if "=" in line and line[0] != "#"
    }
    readers = [root / "worker-service/app/config.py", *root.glob("docker-compose*.yml")]
    known = "\n".join(path.read_text(encoding="utf-8") for path in readers)

    assert {name for name in names if name not in known} == set()
