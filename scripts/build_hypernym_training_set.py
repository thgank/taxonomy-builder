#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "worker-service"))

from app.pipeline.taxonomy_build.hypernym_label_sources import (  # noqa: E402
    load_llm_label_rows,
    load_report_relation_rows,
    merge_label_rows,
)
from app.pipeline.taxonomy_build.hypernym_training_data import (  # noqa: E402
    HypernymTrainingRow,
    build_evalution_rows,
    build_hyperlex_rows,
    build_semeval_rows,
    build_wordnet_rows,
    dedupe_rows,
    write_training_rows_jsonl,
)


def build_unified_training_rows(
    *,
    wordnet_dict_dir: str | None,
    hyperlex_path: str | None,
    semeval_path: str | None,
    evalution_path: str | None,
    llm_labels_path: str | None,
    report_dirs: list[str],
) -> tuple[list[HypernymTrainingRow], dict]:
    groups: list[list[HypernymTrainingRow]] = []
    manifest: dict[str, dict[str, int | str]] = {}
    if wordnet_dict_dir:
        rows = build_wordnet_rows(wordnet_dict_dir)
        groups.append(rows)
        manifest["wordnet"] = {"rows": len(rows), "path": wordnet_dict_dir}
    if hyperlex_path:
        rows = build_hyperlex_rows(hyperlex_path)
        groups.append(rows)
        manifest["hyperlex"] = {"rows": len(rows), "path": hyperlex_path}
    if semeval_path:
        rows = build_semeval_rows(semeval_path)
        groups.append(rows)
        manifest["semeval2018_task9"] = {"rows": len(rows), "path": semeval_path}
    if evalution_path:
        rows = build_evalution_rows(evalution_path)
        groups.append(rows)
        manifest["evalution"] = {"rows": len(rows), "path": evalution_path}
    if llm_labels_path:
        rows = load_llm_label_rows(llm_labels_path)
        groups.append(rows)
        manifest["llm_labels"] = {"rows": len(rows), "path": llm_labels_path}
    if report_dirs:
        report_rows: list[HypernymTrainingRow] = []
        for report_dir in report_dirs:
            report_rows.extend(load_report_relation_rows(report_dir))
        report_rows = dedupe_rows(report_rows)
        groups.append(report_rows)
        manifest["local_reports"] = {"rows": len(report_rows), "path": ",".join(report_dirs)}
    merged = merge_label_rows(*groups)
    positives = sum(1 for row in merged if row.label == 1)
    negatives = sum(1 for row in merged if row.label == 0)
    manifest["summary"] = {
        "rows": len(merged),
        "positives": positives,
        "negatives": negatives,
    }
    return merged, manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a unified hypernym training dataset.")
    parser.add_argument("--wordnet-dict-dir", default="")
    parser.add_argument("--hyperlex-path", default="")
    parser.add_argument("--semeval-path", default="")
    parser.add_argument("--evalution-path", default="")
    parser.add_argument("--llm-labels-path", default="")
    parser.add_argument("--report-dir", action="append", default=[])
    parser.add_argument("--output", default=str(REPO_ROOT / "data" / "datasets" / "hypernym" / "training_rows.jsonl"))
    parser.add_argument("--manifest-output", default=str(REPO_ROOT / "data" / "datasets" / "hypernym" / "manifest.json"))
    args = parser.parse_args()

    rows, manifest = build_unified_training_rows(
        wordnet_dict_dir=args.wordnet_dict_dir or None,
        hyperlex_path=args.hyperlex_path or None,
        semeval_path=args.semeval_path or None,
        evalution_path=args.evalution_path or None,
        llm_labels_path=args.llm_labels_path or None,
        report_dirs=args.report_dir,
    )
    output_path = write_training_rows_jsonl(rows, args.output)
    manifest_path = Path(args.manifest_output)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps(manifest, indent=2))
    print(f"Saved dataset: {output_path}")
    print(f"Saved manifest: {manifest_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
