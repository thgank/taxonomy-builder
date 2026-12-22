from __future__ import annotations

import json
from pathlib import Path

from research.config import load_config
from research.datasets.arxiv_loader import load_arxiv_subset
from research.datasets.arxiv_pdf_downloader import ArxivPdfRecord, fetch_arxiv_entries
from research.datasets.pdf_corpus_loader import load_pdf_corpus
from research.datasets.schema import ResearchDocument, read_jsonl, write_jsonl
from research.datasets.wikipedia_curated import clean_extract
from research.evaluation.classification_metrics import classification_metrics
from research.evaluation.label_mapping import apply_label_mapping, map_clusters_to_labels
from research.evaluation.taxonomy_metrics import taxonomy_graph_metrics
from research.run_experiment import main
from research.service_runner.export_taxonomy import normalize_taxonomy_export
from research.visualization.taxonomy_plots import _hierarchy_layout, _simplify_leaf_band, _wrap_taxonomy_label


def test_jsonl_round_trip(tmp_path: Path):
    docs = [
        ResearchDocument(
            doc_id="d1",
            text="Graph models classify documents.",
            label="cs.CL",
            labels=("cs.CL",),
            source="unit",
        )
    ]
    path = tmp_path / "corpus.jsonl"

    write_jsonl(path, docs)
    loaded = read_jsonl(path)

    assert loaded == docs


def test_wikipedia_extract_cleaning_removes_reference_tail_and_keeps_paragraph_text():
    raw = (
        "Machine learning is a field of study in artificial intelligence. "
        "It develops statistical algorithms that can learn from data and generalise to unseen data.\n\n"
        "Applications include language processing, computer vision, medicine, finance, and robotics. "
        "Many systems use models trained from examples to make predictions or decisions.\n\n"
        "References\n\n"
        "1. Citation text that should not enter the corpus."
    )

    cleaned = clean_extract(raw, max_chars=5000)

    assert "References" not in cleaned
    assert "Citation text" not in cleaned
    assert "Applications include language processing" in cleaned


def test_arxiv_loader_filters_and_samples_categories(tmp_path: Path):
    path = tmp_path / "arxiv.jsonl"
    rows = [
        {"id": "1", "title": "Language", "abstract": "NLP abstract", "categories": "cs.CL cs.AI"},
        {"id": "2", "title": "Vision", "abstract": "CV abstract", "categories": "cs.CV"},
        {"id": "3", "title": "Other", "abstract": "Math abstract", "categories": "math.OC"},
    ]
    path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")

    docs = load_arxiv_subset(path, categories=("cs.CL", "cs.CV"), docs_per_category=1)

    assert [doc.doc_id for doc in docs] == ["1", "2"]
    assert [doc.label for doc in docs] == ["cs.CL", "cs.CV"]


def test_arxiv_api_parser_extracts_pdf_link(monkeypatch):
    payload = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <id>http://arxiv.org/abs/2401.00001v1</id>
    <title> Test Paper </title>
    <summary> Test abstract. </summary>
    <link href="http://arxiv.org/pdf/2401.00001v1" rel="related" title="pdf" type="application/pdf"/>
  </entry>
</feed>"""

    class _Resp:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def read(self):
            return payload

    monkeypatch.setattr("urllib.request.urlopen", lambda *_args, **_kwargs: _Resp())

    entries = fetch_arxiv_entries(
        "cs.CL",
        start=0,
        max_results=1,
        timeout_sec=1,
        user_agent="unit",
    )

    assert entries == [
        {
            "arxiv_id": "2401.00001v1",
            "title": "Test Paper",
            "abstract": "Test abstract.",
            "pdf_url": "http://arxiv.org/pdf/2401.00001v1",
            "source_url": "http://arxiv.org/abs/2401.00001v1",
        }
    ]


def test_pdf_corpus_loader_reads_manifest_and_extracts_text(tmp_path: Path, monkeypatch):
    corpus_dir = tmp_path / "corpus"
    pdf_dir = corpus_dir / "pdfs" / "cs_CL"
    pdf_dir.mkdir(parents=True)
    pdf_path = pdf_dir / "paper.pdf"
    pdf_path.write_bytes(b"%PDF fake")
    manifest = ArxivPdfRecord(
        arxiv_id="2401.00001v1",
        category="cs.CL",
        title="Paper",
        abstract="Abstract",
        pdf_url="http://arxiv.org/pdf/2401.00001v1",
        pdf_path="pdfs/cs_CL/paper.pdf",
        source_url="http://arxiv.org/abs/2401.00001v1",
    )
    (corpus_dir / "manifest.jsonl").write_text(json.dumps(manifest.__dict__), encoding="utf-8")
    monkeypatch.setattr(
        "research.datasets.pdf_corpus_loader.extract_pdf_text",
        lambda *_args, **_kwargs: "Extracted PDF text.",
    )

    docs = load_pdf_corpus(corpus_dir)

    assert len(docs) == 1
    assert docs[0].label == "cs.CL"
    assert docs[0].text == "Extracted PDF text."


def test_label_mapping_and_classification_metrics():
    true = ["a", "a", "b", "b"]
    pred = ["x", "x", "y", "y"]

    mapping = map_clusters_to_labels(true, pred)
    mapped = apply_label_mapping(pred, mapping)
    metrics = classification_metrics(true, pred)

    assert mapped == true
    assert metrics["f1_macro"] == 1.0


def test_taxonomy_graph_metrics_reports_lcr_and_depth():
    metrics = taxonomy_graph_metrics(
        ["root", "model", "data", "orphan"],
        [("root", "model"), ("root", "data")],
    )

    assert metrics["coverage"] == 0.75
    assert metrics["largest_component_ratio"] == 0.75
    assert metrics["max_depth"] == 1
    assert metrics["disconnected_concept_count"] == 1


def test_normalize_taxonomy_export_resolves_ids():
    normalized = normalize_taxonomy_export(
        {
            "nodes": [{"id": "1", "label": "model"}, {"id": "2", "label": "palm model"}],
            "edges": [{"parent": "1", "child": "2", "score": 1.0}],
        }
    )

    assert normalized == {"nodes": ["model", "palm model"], "edges": [("model", "palm model")]}


def test_taxonomy_label_wrapper_breaks_long_labels():
    label = "natural language processing concept for multilingual systems"
    wrapped = _wrap_taxonomy_label(label, width=16, max_lines=3)

    assert "\n" in wrapped
    assert wrapped.count("\n") <= 2


def test_hierarchy_layout_places_children_below_parents():
    import networkx as nx

    edges = [("root", "machine learning"), ("root", "computer vision"), ("machine learning", "deep learning")]
    graph = nx.DiGraph()
    graph.add_edges_from(edges)

    pos = _hierarchy_layout(graph, {"root": 0, "machine learning": 1, "computer vision": 1, "deep learning": 2})

    assert pos["root"][1] > pos["machine learning"][1]
    assert pos["machine learning"][1] == pos["computer vision"][1]
    assert pos["machine learning"][1] > pos["deep learning"][1]


def test_simplify_leaf_band_keeps_subset_and_aggregate_marker():
    edges = [
        ("root", "topic"),
        ("topic", "apple"),
        ("topic", "banana"),
        ("topic", "cranberry"),
        ("topic", "dragon fruit"),
    ]

    simplified = _simplify_leaf_band(edges, max_children_per_parent=2)

    assert ("root", "topic") in simplified
    assert len([edge for edge in simplified if edge[0] == "topic"]) == 3
    assert any(child.startswith("+") for parent, child in simplified if parent == "topic")


def test_research_experiment_dry_run_creates_report(tmp_path: Path):
    config_path = tmp_path / "config.yaml"
    output_dir = tmp_path / "run"
    config_path.write_text(
        f"""
run_id: unit-dry-run
output_dir: {output_dir}
dataset:
  name: twenty_newsgroups
  categories: [comp.graphics, sci.space]
  docs_per_category: 2
  random_state: 42
methods:
  enabled: [lda, agglomerative, service]
  num_topics: 3
  max_features: 100
  embedding_backend: tfidf_svd
  embedding_dim: 8
  service_enabled: false
plots:
  enabled: true
  projection: pca
  max_points: 100
""",
        encoding="utf-8",
    )

    config = load_config(config_path)
    assert config.run_id == "unit-dry-run"
    assert config.methods.service_params == {}

    exit_code = main(["--config", str(config_path), "--dry-run", "--skip-service"])

    assert exit_code == 0
    assert (output_dir / "paper_summary.md").exists()
    assert (output_dir / "metrics" / "classification_metrics.csv").exists()
    assert (output_dir / "figures" / "f1_comparison.png").exists()
    assert (output_dir / "methods" / "taxonomy_service" / "service_dry_run.json").exists()
