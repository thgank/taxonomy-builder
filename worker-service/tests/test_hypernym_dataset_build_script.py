import importlib.util
from pathlib import Path


def _load_script_module(script_name: str):
    repo_root = Path(__file__).resolve().parents[2]
    script_path = repo_root / "scripts" / script_name
    spec = importlib.util.spec_from_file_location(script_name.replace(".py", ""), script_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_build_unified_training_rows_merges_wordnet_and_report_rows(tmp_path):
    module = _load_script_module("build_hypernym_training_set.py")
    dict_dir = tmp_path / "wordnet" / "dict"
    dict_dir.mkdir(parents=True)
    (dict_dir / "data.noun").write_text(
        "\n".join(
            [
                "00001740 03 n 01 palm_model 0 001 @ 00001930 n 0000 | child synset",
                "00001930 03 n 01 model 0 000 | parent synset",
            ]
        ),
        encoding="utf-8",
    )
    report_dir = tmp_path / "report"
    report_dir.mkdir()
    (report_dir / "relations.tsv").write_text(
        "parent\tchild\tscore\tmethod\tsemantic_similarity\tlexical_similarity\tcooccurrence_support\n"
        "model\tpreference model\t1.0\tlexical_specialization\t0.0\t0.5\t0.0\n",
        encoding="utf-8",
    )

    rows, manifest = module.build_unified_training_rows(
        wordnet_dict_dir=str(dict_dir),
        hyperlex_path=None,
        semeval_path=None,
        evalution_path=None,
        llm_labels_path=None,
        report_dirs=[str(report_dir)],
    )

    assert rows
    assert "wordnet" in manifest
    assert "local_reports" in manifest
    assert manifest["summary"]["positives"] >= 2


def test_build_unified_training_rows_accepts_optional_llm_labels(tmp_path):
    module = _load_script_module("build_hypernym_training_set.py")
    labels_path = tmp_path / "llm_labels.jsonl"
    labels_path.write_text(
        '{"child":"palm model","parent":"model","label":1,"weight":0.3}\n',
        encoding="utf-8",
    )

    rows, manifest = module.build_unified_training_rows(
        wordnet_dict_dir=None,
        hyperlex_path=None,
        semeval_path=None,
        evalution_path=None,
        llm_labels_path=str(labels_path),
        report_dirs=[],
    )

    assert len(rows) == 1
    assert "llm_labels" in manifest
