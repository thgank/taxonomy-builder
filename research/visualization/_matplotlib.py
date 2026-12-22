from __future__ import annotations

import os
from pathlib import Path


def pyplot():
    os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-taxonomy-research")
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    return plt


def ensure_parent(path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return path

