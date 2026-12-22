from __future__ import annotations

import csv
import json
import random
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable

from app.pipeline.taxonomy_build.hypernym_ranker_features import build_ranker_feature_map


_WORDNET_RNG = random.Random(42)


@dataclass(frozen=True)
class HypernymTrainingRow:
    child: str
    parent: str
    label: int
    source: str
    relation_type: str
    split: str
    weight: float
    features: dict[str, float] = field(default_factory=dict)
    metadata: dict[str, str | int | float] = field(default_factory=dict)
    graded_score: float | None = None


def row_to_dict(row: HypernymTrainingRow) -> dict:
    return asdict(row)


def write_training_rows_jsonl(rows: Iterable[HypernymTrainingRow], path: str | Path) -> Path:
    out_path = Path(path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row_to_dict(row), ensure_ascii=True))
            handle.write("\n")
    return out_path


def load_training_rows_jsonl(path: str | Path) -> list[HypernymTrainingRow]:
    rows: list[HypernymTrainingRow] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for raw in handle:
            raw = raw.strip()
            if not raw:
                continue
            data = json.loads(raw)
            rows.append(
                HypernymTrainingRow(
                    child=str(data["child"]),
                    parent=str(data["parent"]),
                    label=int(data["label"]),
                    source=str(data["source"]),
                    relation_type=str(data["relation_type"]),
                    split=str(data.get("split", "train")),
                    weight=float(data.get("weight", 1.0)),
                    features={str(k): float(v) for k, v in (data.get("features") or {}).items()},
                    metadata={str(k): v for k, v in (data.get("metadata") or {}).items()},
                    graded_score=float(data["graded_score"]) if data.get("graded_score") is not None else None,
                )
            )
    return rows


def assign_split(index: int, *, train_ratio: float = 0.8, dev_ratio: float = 0.1) -> str:
    mod = index % 100
    train_cut = int(train_ratio * 100)
    dev_cut = int((train_ratio + dev_ratio) * 100)
    if mod < train_cut:
        return "train"
    if mod < dev_cut:
        return "dev"
    return "test"


def dedupe_rows(rows: Iterable[HypernymTrainingRow]) -> list[HypernymTrainingRow]:
    best_by_key: dict[tuple[str, str, int, str], HypernymTrainingRow] = {}
    for row in rows:
        key = (row.child.strip().lower(), row.parent.strip().lower(), row.label, row.source)
        current = best_by_key.get(key)
        if current is None or row.weight > current.weight:
            best_by_key[key] = row
    return list(best_by_key.values())


def _normalize_word(word: str) -> str:
    return word.replace("_", " ").strip().lower()


def _parse_wordnet_data_line(line: str) -> tuple[str, tuple[str, ...], tuple[tuple[str, str, str], ...]] | None:
    if not line or line.startswith("  "):
        return None
    head = line.split(" | ", 1)[0].strip()
    if not head:
        return None
    parts = head.split()
    if len(parts) < 5:
        return None
    try:
        offset = parts[0]
        word_count = int(parts[3], 16)
    except ValueError:
        return None
    idx = 4
    lemmas: list[str] = []
    for _ in range(word_count):
        if idx + 1 >= len(parts):
            return None
        lemmas.append(_normalize_word(parts[idx]))
        idx += 2
    if idx >= len(parts):
        return None
    try:
        pointer_count = int(parts[idx])
    except ValueError:
        return None
    idx += 1
    pointers: list[tuple[str, str, str]] = []
    for _ in range(pointer_count):
        if idx + 3 >= len(parts):
            break
        symbol = parts[idx]
        target = parts[idx + 1]
        pos = parts[idx + 2]
        idx += 4
        pointers.append((symbol, target, pos))
    return offset, tuple(lemmas), tuple(pointers)


def build_wordnet_rows(
    dict_dir: str | Path,
    *,
    max_negatives_per_positive: int = 1,
) -> list[HypernymTrainingRow]:
    dict_path = Path(dict_dir)
    noun_data_path = dict_path / "data.noun"
    if not noun_data_path.exists():
        raise FileNotFoundError(f"Missing WordNet noun data file: {noun_data_path}")

    synset_lemmas: dict[str, tuple[str, ...]] = {}
    child_to_parents: dict[str, tuple[str, ...]] = {}
    parent_to_children: dict[str, list[str]] = {}
    for raw in noun_data_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        parsed = _parse_wordnet_data_line(raw)
        if parsed is None:
            continue
        offset, lemmas, pointers = parsed
        synset_lemmas[offset] = lemmas
        parent_ids = tuple(target for symbol, target, pos in pointers if symbol in {"@", "@i"} and pos == "n")
        if parent_ids:
            child_to_parents[offset] = parent_ids
            for parent_id in parent_ids:
                parent_to_children.setdefault(parent_id, []).append(offset)

    rows: list[HypernymTrainingRow] = []
    positive_pairs: set[tuple[str, str]] = set()
    for child_synset, parent_ids in child_to_parents.items():
        child_words = synset_lemmas.get(child_synset, ())
        for parent_id in parent_ids:
            parent_words = synset_lemmas.get(parent_id, ())
            for child in child_words:
                for parent in parent_words:
                    if not child or not parent or child == parent:
                        continue
                    positive_pairs.add((child, parent))

    for index, (child, parent) in enumerate(sorted(positive_pairs)):
        rows.append(
            HypernymTrainingRow(
                child=child,
                parent=parent,
                label=1,
                source="wordnet",
                relation_type="hypernym",
                split=assign_split(index),
                weight=1.0,
                features=build_ranker_feature_map(parent=parent, child=child),
                metadata={"dataset": "wordnet"},
            )
        )

    negative_pairs: set[tuple[str, str]] = set()
    for child, parent in positive_pairs:
        negative_pairs.add((parent, child))

    for parent_id, child_ids in parent_to_children.items():
        if len(child_ids) < 2:
            continue
        limited_children = child_ids[: min(len(child_ids), 8)]
        for idx, left_id in enumerate(limited_children):
            for right_id in limited_children[idx + 1 :]:
                left_words = synset_lemmas.get(left_id, ())
                right_words = synset_lemmas.get(right_id, ())
                if left_words and right_words:
                    negative_pairs.add((left_words[0], right_words[0]))
                    negative_pairs.add((right_words[0], left_words[0]))
    negatives = sorted(pair for pair in negative_pairs if pair not in positive_pairs)
    if max_negatives_per_positive > 0 and len(negatives) > len(positive_pairs) * max_negatives_per_positive:
        negatives = _WORDNET_RNG.sample(negatives, len(positive_pairs) * max_negatives_per_positive)
    start = len(rows)
    for offset, (child, parent) in enumerate(sorted(negatives), start=start):
        rows.append(
            HypernymTrainingRow(
                child=child,
                parent=parent,
                label=0,
                source="wordnet",
                relation_type="hard_negative",
                split=assign_split(offset),
                weight=0.9,
                features=build_ranker_feature_map(parent=parent, child=child),
                metadata={"dataset": "wordnet"},
            )
        )
    return dedupe_rows(rows)


def _tsv_reader(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        sample = handle.read(4096)
        handle.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters="\t,")
        return list(csv.DictReader(handle, dialect=dialect))


def build_hyperlex_rows(path: str | Path) -> list[HypernymTrainingRow]:
    rows: list[HypernymTrainingRow] = []
    for index, item in enumerate(_tsv_reader(Path(path))):
        child = str(item.get("word1") or item.get("child") or item.get("term") or "").strip().lower()
        parent = str(item.get("word2") or item.get("parent") or item.get("hypernym") or "").strip().lower()
        if not child or not parent:
            continue
        graded_raw = item.get("score") or item.get("graded_score") or item.get("rating") or item.get("avg")
        graded_score = float(graded_raw) if graded_raw is not None and str(graded_raw).strip() else None
        label = 1 if graded_score is None or graded_score >= 0.5 else 0
        rows.append(
            HypernymTrainingRow(
                child=child,
                parent=parent,
                label=label,
                source="hyperlex",
                relation_type="graded_hypernym",
                split=assign_split(index),
                weight=0.7,
                features=build_ranker_feature_map(parent=parent, child=child),
                metadata={"dataset": "hyperlex"},
                graded_score=graded_score,
            )
        )
    return dedupe_rows(rows)


def build_semeval_rows(path: str | Path) -> list[HypernymTrainingRow]:
    rows: list[HypernymTrainingRow] = []
    with Path(path).open("r", encoding="utf-8") as handle:
        for index, raw in enumerate(handle):
            raw = raw.strip()
            if not raw:
                continue
            parts = raw.split("\t")
            child = parts[0].strip().lower()
            hypernyms = [part.strip().lower() for part in parts[1:] if part.strip()]
            for hypernym in hypernyms:
                rows.append(
                    HypernymTrainingRow(
                        child=child,
                        parent=hypernym,
                        label=1,
                        source="semeval2018_task9",
                        relation_type="hypernym_discovery",
                        split=assign_split(index),
                        weight=0.8,
                        features=build_ranker_feature_map(parent=hypernym, child=child),
                        metadata={"dataset": "semeval2018_task9"},
                    )
                )
    return dedupe_rows(rows)


def build_evalution_rows(path: str | Path) -> list[HypernymTrainingRow]:
    rows: list[HypernymTrainingRow] = []
    for index, item in enumerate(_tsv_reader(Path(path))):
        child = str(item.get("word1") or item.get("term1") or item.get("child") or "").strip().lower()
        parent = str(item.get("word2") or item.get("term2") or item.get("parent") or "").strip().lower()
        relation = str(item.get("relation") or item.get("relation_type") or "").strip().lower()
        if not child or not parent or not relation:
            continue
        label = 1 if relation == "hypernym" else 0
        relation_type = relation if relation else ("hypernym" if label else "non_hypernym")
        rows.append(
            HypernymTrainingRow(
                child=child,
                parent=parent,
                label=label,
                source="evalution",
                relation_type=relation_type,
                split=assign_split(index),
                weight=0.85 if label else 0.7,
                features=build_ranker_feature_map(parent=parent, child=child),
                metadata={"dataset": "evalution"},
            )
        )
    return dedupe_rows(rows)
