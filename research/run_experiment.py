from __future__ import annotations

import argparse
import csv
import json
import warnings
from pathlib import Path

import numpy as np

from research.baselines.agglomerative_baseline import run_agglomerative, save_linkage_matrix
from research.baselines.bertopic_baseline import run_bertopic_or_fallback
from research.baselines.common import MethodResult
from research.baselines.lda_baseline import run_lda
from research.config import ExperimentConfig, load_config
from research.datasets.arxiv_loader import load_arxiv_subset
from research.datasets.newsgroups_loader import load_newsgroups_subset
from research.datasets.pdf_corpus_loader import load_pdf_corpus
from research.datasets.schema import ResearchDocument, read_jsonl, write_jsonl, write_label_distribution
from research.evaluation.classification_metrics import classification_metrics, confusion_matrix_data
from research.evaluation.clustering_metrics import clustering_metrics
from research.evaluation.label_mapping import map_clusters_to_labels
from research.evaluation.taxonomy_metrics import taxonomy_graph_metrics
from research.evaluation.topic_quality import topic_quality_metrics
from research.preprocessing.clean_text import corpus_texts
from research.preprocessing.features import build_embeddings
from research.reports.build_report import build_paper_summary
from research.service_runner.export_taxonomy import normalize_taxonomy_export
from research.service_runner.upload_and_run_service import run_service_pipeline
from research.visualization.comparison_plots import (
    plot_confusion_matrix,
    plot_grouped_metrics,
    plot_metric_bars,
)
from research.visualization.data_plots import (
    plot_class_distribution,
    plot_document_length_distribution,
    plot_top_words,
)
from research.visualization.embedding_plots import plot_embedding_projection, project_embeddings
from research.visualization.taxonomy_plots import (
    plot_dendrogram,
    plot_depth_distribution,
    plot_taxonomy_tree,
    plot_taxonomy_tree_paper,
)
from research.visualization.topic_plots import (
    plot_topic_frequency,
    plot_topic_similarity_heatmap,
    plot_top_words_per_topic,
)


def main(argv: list[str] | None = None) -> int:
    warnings.filterwarnings("ignore", category=RuntimeWarning, module="sklearn")
    parser = argparse.ArgumentParser(description="Run taxonomy research experiment")
    parser.add_argument("--config", required=True)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-service", action="store_true")
    args = parser.parse_args(argv)

    config = load_config(args.config)
    output_dir = Path(config.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    docs = _load_documents(config, dry_run=args.dry_run)
    write_jsonl(output_dir / "corpus.jsonl", docs)
    write_label_distribution(output_dir / "labels.csv", docs)
    (output_dir / "config.json").write_text(
        json.dumps(_config_to_json(config), ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    texts = corpus_texts(docs)
    true_labels = [doc.label for doc in docs]
    n_topics = config.methods.num_topics or max(2, len(set(true_labels)))
    embeddings = build_embeddings(
        texts,
        backend=config.methods.embedding_backend,
        dim=config.methods.embedding_dim,
        max_features=config.methods.max_features,
        cache_path=output_dir / "embeddings.npy",
    )

    method_results = _run_methods(config, docs, embeddings, n_topics, args)
    metrics = _evaluate_methods(method_results, embeddings, texts, output_dir)
    figures = _make_figures(config, docs, embeddings, method_results, metrics, output_dir)
    build_paper_summary(
        output_dir / "paper_summary.md",
        run_id=config.run_id,
        dataset_name=config.dataset.name,
        metrics=metrics,
        figures=figures,
    )
    return 0


def _load_documents(config: ExperimentConfig, *, dry_run: bool) -> list[ResearchDocument]:
    if dry_run:
        return _synthetic_documents()
    dataset = config.dataset
    if dataset.name == "jsonl":
        if not dataset.path:
            raise ValueError("jsonl dataset requires dataset.path")
        docs = read_jsonl(dataset.path)
        if dataset.max_docs:
            return docs[: dataset.max_docs]
        return docs
    if dataset.name == "arxiv":
        if not dataset.path:
            raise ValueError("arxiv dataset requires dataset.path")
        return load_arxiv_subset(
            dataset.path,
            categories=dataset.categories,
            docs_per_category=dataset.docs_per_category,
            random_state=dataset.random_state,
            text_fields=dataset.text_fields,
            label_field=dataset.label_field,
        )
    if dataset.name == "arxiv_pdf":
        corpus_dir = dataset.corpus_dir or dataset.path
        if not corpus_dir:
            raise ValueError("arxiv_pdf dataset requires dataset.corpus_dir or dataset.path")
        return load_pdf_corpus(
            corpus_dir,
            max_pages=dataset.max_pages,
            max_docs=dataset.max_docs,
        )
    if dataset.name == "twenty_newsgroups":
        return load_newsgroups_subset(
            categories=dataset.categories,
            docs_per_category=dataset.docs_per_category,
            random_state=dataset.random_state,
        )
    raise ValueError(f"Unsupported dataset: {dataset.name}")


def _run_methods(
    config: ExperimentConfig,
    docs: list[ResearchDocument],
    embeddings: np.ndarray,
    n_topics: int,
    args,
) -> list[MethodResult]:
    methods_dir = Path(config.output_dir) / "methods"
    results: list[MethodResult] = []
    enabled = set(config.methods.enabled)
    if "lda" in enabled:
        results.append(
            run_lda(
                docs,
                n_topics=n_topics,
                max_features=config.methods.max_features,
                random_state=config.dataset.random_state,
            )
        )
    if "bertopic" in enabled:
        results.append(run_bertopic_or_fallback(docs, embeddings, n_topics=n_topics))
    if "agglomerative" in enabled:
        results.append(run_agglomerative(docs, embeddings, n_clusters=n_topics))
        save_linkage_matrix(embeddings, methods_dir / "agglomerative" / "linkage.npy")
    for result in results:
        result.save(methods_dir / result.method)
    if "service" in enabled:
        service_dir = methods_dir / "taxonomy_service"
        run_service_pipeline(
            docs,
            output_dir=service_dir,
            collection_name=f"research-{config.run_id}",
            params=config.methods.service_params,
            dry_run=args.dry_run or args.skip_service or not config.methods.service_enabled,
        )
    return results


def _evaluate_methods(
    results: list[MethodResult],
    embeddings: np.ndarray,
    texts: list[str],
    output_dir: Path,
) -> dict[str, list[dict]]:
    metrics_dir = output_dir / "metrics"
    metrics_dir.mkdir(parents=True, exist_ok=True)
    classification_rows: list[dict] = []
    clustering_rows: list[dict] = []
    topic_rows: list[dict] = []
    for result in results:
        classification_rows.append(
            {"method": result.method, **classification_metrics(result.labels, result.predictions)}
        )
        clustering_rows.append(
            {"method": result.method, **clustering_metrics(embeddings, result.labels, result.predictions)}
        )
        topic_rows.append({"method": result.method, **topic_quality_metrics(texts, result.topics)})
        _write_confusion_data(metrics_dir / f"confusion_{result.method}.json", result)
        _write_mapping_data(metrics_dir / f"label_mapping_{result.method}.json", result)
    topic_rows.extend(_service_topic_rows(output_dir))
    taxonomy_rows = _service_taxonomy_rows(output_dir)
    _write_csv(metrics_dir / "classification_metrics.csv", classification_rows)
    _write_csv(metrics_dir / "clustering_metrics.csv", clustering_rows)
    _write_csv(metrics_dir / "topic_quality.csv", topic_rows)
    _write_csv(metrics_dir / "taxonomy_quality.csv", taxonomy_rows)
    return {
        "classification": classification_rows,
        "clustering": clustering_rows,
        "topic_quality": topic_rows,
        "taxonomy_quality": taxonomy_rows,
    }


def _service_taxonomy_rows(output_dir: Path) -> list[dict]:
    export_path = output_dir / "methods" / "taxonomy_service" / "export.json"
    if not export_path.exists():
        return []
    export = json.loads(export_path.read_text(encoding="utf-8"))
    normalized = normalize_taxonomy_export(export)
    return [
        {
            "method": "taxonomy_service",
            **taxonomy_graph_metrics(normalized["nodes"], normalized["edges"]),
        }
    ]


def _service_topic_rows(output_dir: Path) -> list[dict]:
    export_path = output_dir / "methods" / "taxonomy_service" / "export.json"
    if not export_path.exists():
        return []
    export = json.loads(export_path.read_text(encoding="utf-8"))
    normalized = normalize_taxonomy_export(export)
    tokens = [token for label in normalized["nodes"] for token in label.split()]
    diversity = len(set(tokens)) / max(1, len(tokens))
    return [
        {
            "method": "taxonomy_service",
            "topic_count": len(normalized["nodes"]),
            "topic_diversity": diversity,
            "simple_coherence": 0.0,
        }
    ]


def _make_figures(
    config: ExperimentConfig,
    docs: list[ResearchDocument],
    embeddings: np.ndarray,
    results: list[MethodResult],
    metrics: dict[str, list[dict]],
    output_dir: Path,
) -> list[str]:
    if not config.plots.enabled:
        return []
    figures_dir = output_dir / "figures"
    figures: list[str] = []

    def record(path: Path) -> None:
        figures.append(str(path.relative_to(output_dir)))

    plot_class_distribution(docs, figures_dir / "class_distribution.png")
    record(figures_dir / "class_distribution.png")
    plot_document_length_distribution(docs, figures_dir / "document_length_distribution.png")
    record(figures_dir / "document_length_distribution.png")
    plot_top_words(docs, figures_dir / "top_words.png")
    record(figures_dir / "top_words.png")
    plot_embedding_projection(
        embeddings,
        [doc.label for doc in docs],
        figures_dir / "embedding_true_labels_pca.png",
        title="Embedding Projection by True Label",
        method=config.plots.projection,
    )
    record(figures_dir / "embedding_true_labels_pca.png")
    _write_projection_csv(
        figures_dir / "embedding_projection_coordinates.csv",
        docs,
        project_embeddings(embeddings, method=config.plots.projection),
    )
    for result in results:
        plot_embedding_projection(
            embeddings,
            result.predictions,
            figures_dir / f"embedding_predicted_{result.method}.png",
            title=f"Embedding Projection by {result.method}",
            method=config.plots.projection,
        )
        record(figures_dir / f"embedding_predicted_{result.method}.png")
        plot_topic_frequency(
            result.topic_frequencies,
            figures_dir / f"topic_frequency_{result.method}.png",
            title=f"Topic Frequency: {result.method}",
        )
        record(figures_dir / f"topic_frequency_{result.method}.png")
        if result.topics:
            plot_top_words_per_topic(result.topics, figures_dir / f"top_words_{result.method}.png")
            record(figures_dir / f"top_words_{result.method}.png")
            plot_topic_similarity_heatmap(
                _topic_vectors_from_words(result.topics),
                figures_dir / f"topic_similarity_heatmap_{result.method}.png",
                title=f"Topic Similarity: {result.method}",
            )
            record(figures_dir / f"topic_similarity_heatmap_{result.method}.png")
        labels, matrix = confusion_matrix_data(result.labels, result.predictions)
        plot_confusion_matrix(
            labels,
            matrix,
            figures_dir / f"confusion_matrix_{result.method}.png",
            title=f"Confusion Matrix: {result.method}",
        )
        record(figures_dir / f"confusion_matrix_{result.method}.png")
    if metrics["classification"]:
        plot_metric_bars(
            metrics["classification"],
            "f1_macro",
            figures_dir / "f1_comparison.png",
            title="Macro-F1 Comparison",
        )
        record(figures_dir / "f1_comparison.png")
        plot_grouped_metrics(
            metrics["classification"],
            ["precision_macro", "recall_macro", "f1_macro"],
            figures_dir / "precision_recall_f1_comparison.png",
            title="Precision / Recall / F1 Comparison",
        )
        record(figures_dir / "precision_recall_f1_comparison.png")
    if metrics["clustering"]:
        plot_metric_bars(
            metrics["clustering"],
            "normalized_mutual_info",
            figures_dir / "clustering_metric_comparison.png",
            title="NMI Comparison",
        )
        record(figures_dir / "clustering_metric_comparison.png")
    linkage_path = output_dir / "methods" / "agglomerative" / "linkage.npy"
    if linkage_path.exists():
        plot_dendrogram(np.load(linkage_path), figures_dir / "dendrogram_agglomerative.png")
        record(figures_dir / "dendrogram_agglomerative.png")
    service_export = output_dir / "methods" / "taxonomy_service" / "export.json"
    if service_export.exists():
        normalized = normalize_taxonomy_export(json.loads(service_export.read_text(encoding="utf-8")))
        plot_taxonomy_tree(normalized["edges"], figures_dir / "taxonomy_tree_service.png")
        record(figures_dir / "taxonomy_tree_service.png")
        plot_taxonomy_tree_paper(normalized["edges"], figures_dir / "taxonomy_tree_service_paper.png")
        record(figures_dir / "taxonomy_tree_service_paper.png")
        plot_depth_distribution(normalized["edges"], figures_dir / "hierarchy_depth_distribution.png")
        record(figures_dir / "hierarchy_depth_distribution.png")
    return figures


def _write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = sorted({key for row in rows for key in row}) if rows else ["method"]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def _write_confusion_data(path: Path, result: MethodResult) -> None:
    labels, matrix = confusion_matrix_data(result.labels, result.predictions)
    path.write_text(
        json.dumps({"labels": labels, "matrix": matrix}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _write_mapping_data(path: Path, result: MethodResult) -> None:
    mapping = map_clusters_to_labels(result.labels, result.predictions)
    path.write_text(json.dumps(mapping, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")


def _write_projection_csv(path: Path, docs: list[ResearchDocument], coords: np.ndarray) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["doc_id", "label", "x", "y"])
        writer.writeheader()
        for doc, point in zip(docs, coords, strict=False):
            writer.writerow(
                {
                    "doc_id": doc.doc_id,
                    "label": doc.label,
                    "x": float(point[0]),
                    "y": float(point[1]),
                }
            )


def _topic_vectors_from_words(topics: dict[str, list[str]]) -> np.ndarray:
    vocabulary = sorted({word for words in topics.values() for word in words})
    if not vocabulary:
        return np.zeros((0, 0), dtype=float)
    index = {word: idx for idx, word in enumerate(vocabulary)}
    matrix = np.zeros((len(topics), len(vocabulary)), dtype=float)
    for row, words in enumerate(topics.values()):
        for rank, word in enumerate(words):
            matrix[row, index[word]] = max(matrix[row, index[word]], 1.0 / (rank + 1))
    return matrix


def _config_to_json(config: ExperimentConfig) -> dict:
    return {
        "run_id": config.run_id,
        "output_dir": config.output_dir,
        "dataset": config.dataset.__dict__,
        "methods": config.methods.__dict__,
        "plots": config.plots.__dict__,
    }


def _synthetic_documents() -> list[ResearchDocument]:
    rows = [
        ("ml-1", "Graph neural networks learn node embeddings for molecular prediction.", "machine_learning"),
        ("ml-2", "Supervised classifiers optimize loss functions on training data.", "machine_learning"),
        ("ml-3", "Transformer models learn contextual embeddings for language tasks.", "machine_learning"),
        ("space-1", "Mars missions study planetary geology and orbital trajectories.", "space"),
        ("space-2", "Telescopes observe galaxies, stars, and cosmic radiation.", "space"),
        ("space-3", "Rocket propulsion systems launch satellites into orbit.", "space"),
        ("sport-1", "Baseball teams score runs with pitching and batting strategy.", "sports"),
        ("sport-2", "Football players train for defense, passing, and field position.", "sports"),
        ("sport-3", "Tennis matches involve serves, rallies, and tournament rankings.", "sports"),
    ]
    return [
        ResearchDocument(doc_id=doc_id, text=text, title="", label=label, labels=(label,), source="synthetic")
        for doc_id, text, label in rows
    ]


if __name__ == "__main__":
    raise SystemExit(main())
