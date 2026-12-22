from pathlib import Path

from app.pipeline.taxonomy_build.hypernym_training_data import (
    build_hyperlex_rows,
    build_wordnet_rows,
    load_training_rows_jsonl,
    write_training_rows_jsonl,
)


def test_build_wordnet_rows_extracts_positive_and_negative_pairs(tmp_path):
    dict_dir = tmp_path / "dict"
    dict_dir.mkdir()
    (dict_dir / "data.noun").write_text(
        "\n".join(
            [
                "00001740 03 n 01 palm_model 0 001 @ 00001930 n 0000 | child synset",
                "00001930 03 n 01 model 0 000 | parent synset",
                "00002100 03 n 01 reward_model 0 001 @ 00001930 n 0000 | sibling child",
            ]
        ),
        encoding="utf-8",
    )

    rows = build_wordnet_rows(dict_dir)

    positives = {(row.child, row.parent) for row in rows if row.label == 1}
    negatives = {(row.child, row.parent) for row in rows if row.label == 0}
    assert ("palm model", "model") in positives
    assert ("reward model", "model") in positives
    assert ("model", "palm model") in negatives
    assert ("palm model", "reward model") in negatives or ("reward model", "palm model") in negatives


def test_hyperlex_rows_and_jsonl_roundtrip(tmp_path):
    dataset_path = tmp_path / "hyperlex.tsv"
    dataset_path.write_text(
        "word1\tword2\tscore\n"
        "palm model\tmodel\t0.93\n"
        "rlhf\tturing test\t0.11\n",
        encoding="utf-8",
    )

    rows = build_hyperlex_rows(dataset_path)
    output_path = tmp_path / "rows.jsonl"
    write_training_rows_jsonl(rows, output_path)
    loaded = load_training_rows_jsonl(output_path)

    assert len(loaded) == 2
    assert loaded[0].source == "hyperlex"
    assert loaded[0].graded_score == 0.93
    assert loaded[1].label == 0
