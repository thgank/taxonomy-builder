from __future__ import annotations

from collections import Counter
from pathlib import Path

from research.datasets.schema import ResearchDocument
from research.preprocessing.clean_text import document_lengths, top_words
from research.visualization._matplotlib import ensure_parent, pyplot


def plot_class_distribution(docs: list[ResearchDocument], output_path: str | Path) -> None:
    plt = pyplot()
    counts = Counter(doc.label for doc in docs)
    labels = list(counts)
    values = [counts[label] for label in labels]
    fig, ax = plt.subplots(figsize=(max(6, len(labels) * 0.8), 4))
    ax.bar(labels, values, color="#315c72")
    ax.set_title("Class Distribution")
    ax.set_ylabel("Documents")
    ax.tick_params(axis="x", rotation=35)
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)


def plot_document_length_distribution(docs: list[ResearchDocument], output_path: str | Path) -> None:
    plt = pyplot()
    fig, ax = plt.subplots(figsize=(7, 4))
    ax.hist(document_lengths(docs), bins=30, color="#7a9e7e")
    ax.set_title("Document Length Distribution")
    ax.set_xlabel("Words")
    ax.set_ylabel("Documents")
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)


def plot_top_words(docs: list[ResearchDocument], output_path: str | Path, *, top_n: int = 20) -> None:
    plt = pyplot()
    words = top_words(docs, top_n=top_n)
    labels = [word for word, _count in words][::-1]
    values = [count for _word, count in words][::-1]
    fig, ax = plt.subplots(figsize=(7, 6))
    ax.barh(labels, values, color="#b8754b")
    ax.set_title(f"Top {top_n} Words")
    ax.set_xlabel("Frequency")
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)

