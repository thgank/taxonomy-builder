from __future__ import annotations

from pathlib import Path

import numpy as np

from research.visualization._matplotlib import ensure_parent, pyplot


def project_embeddings(embeddings: np.ndarray, *, method: str = "pca", random_state: int = 42) -> np.ndarray:
    if embeddings.shape[1] == 2:
        return embeddings
    if embeddings.shape[0] <= 12:
        if embeddings.shape[1] == 1:
            return np.column_stack([embeddings[:, 0], np.zeros(embeddings.shape[0])])
        return embeddings[:, :2]
    if method == "tsne":
        from sklearn.manifold import TSNE

        perplexity = max(2, min(30, embeddings.shape[0] // 3))
        return TSNE(n_components=2, random_state=random_state, perplexity=perplexity).fit_transform(embeddings)
    try:
        if method == "umap":
            import umap  # type: ignore

            return umap.UMAP(n_components=2, random_state=random_state).fit_transform(embeddings)
    except Exception:
        pass
    from sklearn.decomposition import PCA

    return PCA(n_components=2, random_state=random_state).fit_transform(embeddings)


def plot_embedding_projection(
    embeddings: np.ndarray,
    labels: list[str],
    output_path: str | Path,
    *,
    title: str,
    method: str = "pca",
) -> None:
    plt = pyplot()
    coords = project_embeddings(embeddings, method=method)
    unique = sorted(set(labels))
    color_map = {label: idx for idx, label in enumerate(unique)}
    colors = [color_map[label] for label in labels]
    fig, ax = plt.subplots(figsize=(7, 6))
    scatter = ax.scatter(coords[:, 0], coords[:, 1], c=colors, cmap="tab20", s=16, alpha=0.78)
    ax.set_title(title)
    ax.set_xlabel("Dimension 1")
    ax.set_ylabel("Dimension 2")
    if len(unique) <= 15:
        handles, _ = scatter.legend_elements()
        ax.legend(handles, unique, loc="best", fontsize=7)
    fig.tight_layout()
    fig.savefig(ensure_parent(output_path), dpi=180)
    plt.close(fig)
