#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from research.datasets.wikipedia_curated import build_wikipedia_corpus


def main() -> int:
    parser = argparse.ArgumentParser(description="Build curated Wikipedia JSONL research corpus")
    parser.add_argument("--output", default="data/research/wikipedia_10topic_200/corpus.jsonl")
    parser.add_argument("--docs-per-category", type=int, default=20)
    parser.add_argument("--min-chars", type=int, default=900)
    parser.add_argument("--max-chars", type=int, default=5000)
    parser.add_argument("--sleep-sec", type=float, default=0.1)
    args = parser.parse_args()

    output = Path(args.output)
    result = build_wikipedia_corpus(
        output,
        docs_per_category=args.docs_per_category,
        min_chars=args.min_chars,
        max_chars=args.max_chars,
        sleep_sec=args.sleep_sec,
    )
    summary = {
        "output": str(output),
        "document_count": len(result.docs),
        "skipped": list(result.skipped),
    }
    summary_path = output.with_name("build_summary.json")
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
