from __future__ import annotations

from pathlib import Path

import numpy as np

from research.visualization._matplotlib import ensure_parent, pyplot


def plot_topic_frequency(topic_frequencies: dict[str, int], output_path: str | Path, *, title: str) -> None:
    plt = pyplot()
    items = sorted(topic_frequencies.items(), key=lambda item: item[1], reverse=True)
    labels = [item[0] for item in items]
    values = [item[1] for item in items]
    fig, ax = plt.subplots(figsize=(max(6, len(labels) * 0.55), 4))
    ax.bar(labels, values, color="#466a92")
    ax.set_title(title)
    ax.set_ylabel("Documents")
    ax.tick_params(axis="x", rotation=35)
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)


def plot_top_words_per_topic(topics: dict[str, list[str]], output_path: str | Path) -> None:
    plt = pyplot()
    lines = [f"{topic}: {', '.join(words[:8])}" for topic, words in sorted(topics.items())]
    fig, ax = plt.subplots(figsize=(8, max(4, len(lines) * 0.35)))
    ax.axis("off")
    ax.text(0.01, 0.99, "\n".join(lines), va="top", ha="left", family="monospace", fontsize=9)
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)


def plot_topic_similarity_heatmap(topic_vectors: np.ndarray, output_path: str | Path, *, title: str) -> None:
    plt = pyplot()
    if topic_vectors.size == 0:
        topic_vectors = np.zeros((1, 1))
    norm = np.linalg.norm(topic_vectors, axis=1, keepdims=True)
    norm[norm == 0] = 1.0
    normalized = np.nan_to_num(topic_vectors / norm, nan=0.0, posinf=0.0, neginf=0.0)
    sim = np.nan_to_num(normalized @ normalized.T, nan=0.0, posinf=1.0, neginf=0.0)
    fig, ax = plt.subplots(figsize=(6, 5))
    image = ax.imshow(sim, vmin=0, vmax=1, cmap="viridis")
    ax.set_title(title)
    fig.colorbar(image, ax=ax)
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)
