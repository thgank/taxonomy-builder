from __future__ import annotations

from pathlib import Path

from research.visualization._matplotlib import ensure_parent, pyplot


def plot_metric_bars(rows: list[dict], metric: str, output_path: str | Path, *, title: str) -> None:
    plt = pyplot()
    labels = [str(row["method"]) for row in rows]
    values = [float(row.get(metric) or 0.0) for row in rows]
    fig, ax = plt.subplots(figsize=(max(6, len(labels) * 1.0), 4))
    ax.bar(labels, values, color="#5f6f52")
    ax.set_title(title)
    ax.set_ylabel(metric)
    ax.tick_params(axis="x", rotation=25)
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)


def plot_grouped_metrics(
    rows: list[dict],
    metrics: list[str],
    output_path: str | Path,
    *,
    title: str,
) -> None:
    plt = pyplot()
    labels = [str(row["method"]) for row in rows]
    width = 0.8 / max(1, len(metrics))
    offsets = [idx - ((len(metrics) - 1) / 2) for idx in range(len(metrics))]
    fig, ax = plt.subplots(figsize=(max(7, len(labels) * 1.2), 4.5))
    for metric, offset in zip(metrics, offsets, strict=False):
        values = [float(row.get(metric) or 0.0) for row in rows]
        positions = [idx + (offset * width) for idx in range(len(labels))]
        ax.bar(positions, values, width=width, label=metric)
    ax.set_xticks(range(len(labels)), labels=labels, rotation=25)
    ax.set_title(title)
    ax.set_ylim(0, 1.05)
    ax.legend()
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)


def plot_confusion_matrix(labels: list[str], matrix: list[list[int]], output_path: str | Path, *, title: str) -> None:
    plt = pyplot()
    fig, ax = plt.subplots(figsize=(max(5, len(labels) * 0.7), max(4, len(labels) * 0.6)))
    image = ax.imshow(matrix, cmap="Blues")
    ax.set_title(title)
    ax.set_xticks(range(len(labels)), labels=labels, rotation=45, ha="right")
    ax.set_yticks(range(len(labels)), labels=labels)
    fig.colorbar(image, ax=ax)
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)
