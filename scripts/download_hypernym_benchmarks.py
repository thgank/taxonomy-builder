#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import shutil
import tarfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_DIR = REPO_ROOT / "data" / "datasets" / "hypernym" / "raw"
DEFAULT_DATASETS = {
    "wordnet": {
        "url": "https://wordnetcode.princeton.edu/3.0/WordNet-3.0.tar.gz",
        "archive_type": "tar.gz",
        "license_url": "https://wordnet.princeton.edu/license-and-commercial-use",
        "official_url": "https://wordnet.princeton.edu/",
    },
    "hyperlex": {
        "url": "",
        "archive_type": "plain",
        "license_url": "https://aclanthology.org/J17-4004/",
        "official_url": "https://aclanthology.org/J17-4004/",
        "manual": True,
    },
    "semeval2018_task9": {
        "url": "",
        "archive_type": "plain",
        "license_url": "https://aclanthology.org/S18-1115/",
        "official_url": "https://aclanthology.org/S18-1115/",
        "manual": True,
    },
    "evalution": {
        "url": "",
        "archive_type": "plain",
        "license_url": "https://catalog.ldc.upenn.edu/LDC2020T06",
        "official_url": "https://aclanthology.org/W15-4208/",
        "manual": True,
    },
}


def _download(url: str, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url) as response, output_path.open("wb") as handle:
        shutil.copyfileobj(response, handle)


def _extract(archive_path: Path, destination: Path, archive_type: str) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    if archive_type == "tar.gz":
        with tarfile.open(archive_path, "r:gz") as archive:
            archive.extractall(destination)
        return
    if archive_type == "zip":
        with zipfile.ZipFile(archive_path) as archive:
            archive.extractall(destination)
        return
    shutil.copy2(archive_path, destination / archive_path.name)


def download_dataset(dataset_name: str, dataset_config: dict, output_dir: Path) -> dict:
    target_dir = output_dir / dataset_name
    target_dir.mkdir(parents=True, exist_ok=True)
    url = dataset_config.get("url") or ""
    manual = bool(dataset_config.get("manual")) and not url
    manifest = {
        "dataset": dataset_name,
        "official_url": dataset_config.get("official_url"),
        "license_url": dataset_config.get("license_url"),
        "url": url,
        "downloaded": False,
        "manual": manual,
        "path": str(target_dir),
    }
    if manual:
        return manifest
    archive_name = Path(urllib.parse.urlparse(url).path).name or f"{dataset_name}.bin"
    archive_path = target_dir / archive_name
    _download(url, archive_path)
    _extract(archive_path, target_dir, str(dataset_config.get("archive_type") or "plain"))
    manifest["downloaded"] = True
    manifest["archive"] = str(archive_path)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Download public hypernym datasets into the local workspace.")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--dataset", action="append", default=[], help="Dataset name to download. Defaults to all known datasets.")
    parser.add_argument("--url", action="append", default=[], help="Override dataset=url entries, e.g. hyperlex=https://...")
    args = parser.parse_args()

    selected = args.dataset or list(DEFAULT_DATASETS.keys())
    overrides = {}
    for item in args.url:
        if "=" not in item:
            raise SystemExit(f"Invalid --url override: {item}")
        name, value = item.split("=", 1)
        overrides[name.strip()] = value.strip()

    output_dir = Path(args.output_dir)
    manifest_rows = []
    for dataset_name in selected:
        if dataset_name not in DEFAULT_DATASETS:
            raise SystemExit(f"Unknown dataset: {dataset_name}")
        dataset_config = dict(DEFAULT_DATASETS[dataset_name])
        if dataset_name in overrides:
            dataset_config["url"] = overrides[dataset_name]
            dataset_config["manual"] = False
        manifest_rows.append(download_dataset(dataset_name, dataset_config, output_dir))

    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest_rows, indent=2), encoding="utf-8")
    print(json.dumps(manifest_rows, indent=2))
    print(f"Saved manifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
