from __future__ import annotations

from app.pipeline.term_extraction_constants import TOKEN_RE

DOCUMENT_ARTIFACT_TERMS = {
    "appendix",
    "conference paper",
    "figure",
    "fig",
    "paper",
    "section",
    "see appendix",
    "table",
}
EVALUATION_FRAGMENT_TERMS = {
    "answer choices",
    "choice qa",
    "correct answer",
    "decision making",
    "dev test",
    "glue leaderboard",
    "mt bench",
    "per dataset",
    "outperforms bert",
    "shot evaluation",
    "shot exemplars",
    "shot setting",
    "success rate",
    "test time",
    "validation set",
    "win rate",
    "wmt english",
}
CONTEXTUAL_PREFIXES = {"each", "every", "any"}
CONTEXTUAL_PHRASES = {
    "all tasks",
    "full attention",
    "how much",
    "human performance",
    "masked out",
    "modeling objective",
    "only",
    "original input",
    "original sequence",
    "right context",
    "scaled dot",
    "sentence embed",
}
CONTEXTUAL_MODIFIER_PREFIXES = {
    "all",
    "full",
    "generated",
    "human",
    "left",
    "masked",
    "original",
    "right",
    "unlabeled",
}
WEAK_SINGLE_ANCHORS = {
    "answer",
    "attention",
    "choice",
    "choices",
    "context",
    "data",
    "dataset",
    "datasets",
    "figure",
    "input",
    "model",
    "objective",
    "output",
    "performance",
    "result",
    "results",
    "sequence",
    "task",
    "tasks",
    "target",
    "test",
    "text",
    "token",
    "tokens",
    "training",
    "word",
}
def concept_quality_flags(term: str) -> set[str]:
    t = " ".join(term.lower().strip().split())
    tokens = [x.lower() for x in TOKEN_RE.findall(t)]
    flags: set[str] = set()
    if not t or not tokens:
        flags.add("empty")
        return flags
    if t in DOCUMENT_ARTIFACT_TERMS:
        flags.add("document_artifact")
    if t in EVALUATION_FRAGMENT_TERMS or any(t.startswith(f"{verb} ") for verb in ("outperforms", "underperforms")):
        flags.add("evaluation_artifact")
    if t in CONTEXTUAL_PHRASES or tokens[0] in CONTEXTUAL_PREFIXES:
        flags.add("contextual_phrase")
    if (
        len(tokens) >= 2
        and tokens[0] in CONTEXTUAL_MODIFIER_PREFIXES
        and tokens[-1] in WEAK_SINGLE_ANCHORS
    ):
        flags.add("contextual_phrase")
    if len(tokens) == 1 and tokens[0] in WEAK_SINGLE_ANCHORS:
        flags.add("weak_single_anchor")
    if len(tokens) >= 2 and tokens[-1] in {"answer", "figure", "appendix", "paper", "table"}:
        flags.add("document_artifact")
    if tokens[-1] in {"embed", "dot", "out"}:
        flags.add("truncated_fragment")
    return flags
