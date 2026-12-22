from __future__ import annotations

import json
from pathlib import Path


def build_paper_summary(
    output_path: str | Path,
    *,
    run_id: str,
    dataset_name: str,
    metrics: dict[str, list[dict]],
    figures: list[str],
) -> None:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# Research Run: {run_id}",
        "",
        f"- dataset: `{dataset_name}`",
        "",
        "## Metrics",
        "",
    ]
    for group, rows in metrics.items():
        lines.extend([f"### {group}", ""])
        if not rows:
            lines.extend(["No rows.", ""])
            continue
        headers = list(rows[0])
        lines.append("| " + " | ".join(headers) + " |")
        lines.append("| " + " | ".join("---" for _ in headers) + " |")
        for row in rows:
            lines.append("| " + " | ".join(str(row.get(header, "")) for header in headers) + " |")
        lines.append("")
    lines.extend(["## Figures", ""])
    lines.extend(f"- `{figure}`" for figure in figures)
    lines.append("")
    output_path.write_text("\n".join(lines), encoding="utf-8")
    (output_path.parent / "summary.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "dataset": dataset_name,
                "metrics": metrics,
                "figures": figures,
            },
            ensure_ascii=False,
            indent=2,
            sort_keys=True,
        ),
        encoding="utf-8",
    )
