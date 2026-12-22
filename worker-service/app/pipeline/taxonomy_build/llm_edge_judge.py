"""
Optional second opinion: a language model reads the least certain edges and may reject them.

It adds no edges. The child of a rejected edge goes one class up, so that a tree stays one tree, unless
the child has another class.
"""
from __future__ import annotations

from typing import Any

from app.config import config
from app.job_helper import add_job_event
from app.pipeline.llm_client import judge_edge
from app.pipeline.taxonomy_build.build_context import CONTEXT_CHARS, BuildContext

SYSTEM_PROMPT = (
    "You are a taxonomy edge validator. Judge whether parent -> child is a valid taxonomic relation.\n"
    "Return only valid JSON. Do not include markdown.\n"
    "Be strict: taxonomy edges require a stable subtype/class/narrower-concept relation, not general relatedness."
)


def review_edges(ctx: BuildContext, pairs: list[dict], http_client: Any | None = None) -> list[dict]:
    if not ctx.settings.llm_edge_judge_enabled:
        return pairs
    doubtful = sorted((p for p in pairs if _evidence(p)["method"] != "category"), key=lambda p: p["score"])
    doubtful = doubtful[: max(0, ctx.settings.llm_max_candidates_per_job)]
    verdicts, rejected = 0, []
    for number, pair in enumerate(doubtful, start=1):
        judgment = judge_edge(_payload(ctx, pair), http_client=http_client)
        if judgment is not None:
            verdicts += 1
            _evidence(pair)["llm"] = {
                "model": config.llm_model,
                "decision": judgment.decision,
                "confidence": round(judgment.confidence, 4),
                "relation": judgment.relation,
                "rejection_category": judgment.rejection_category,
                "reason": judgment.reason,
            }
            wrong = judgment.decision in ("reject", "reverse")
            if wrong and judgment.confidence >= ctx.settings.llm_reject_confidence:
                rejected.append(pair)
        if number % 5 == 0 or number == len(doubtful):
            add_job_event(
                ctx.session,
                ctx.job_id,
                "WARN" if number == len(doubtful) and verdicts < number else "INFO",  # no verdict, no change of the edge
                f"LLM edge judge progress: {number}/{len(doubtful)} candidates, {verdicts} verdicts, {len(rejected)} rejected",
            )
    return _without(rejected, pairs, terms=ctx.mentions)


def _without(rejected: list[dict], pairs: list[dict], terms: Any) -> list[dict]:
    dropped = set()

    def classes(label: str) -> list[str]:
        return [p["hypernym"] for p in pairs if p["hyponym"] == label and id(p) not in dropped]

    def depth(label: str) -> int:
        return 1 + max(map(depth, classes(label)), default=-1)

    for pair in sorted(rejected, key=lambda p: depth(p["hyponym"])):
        higher = classes(pair["hypernym"])
        if higher and len(classes(pair["hyponym"])) == 1:
            _evidence(pair)["llm"]["rejected_parent"] = pair["hypernym"]
            pair["hypernym"] = higher[0]
        else:
            dropped.add(id(pair))
    kept = [p for p in pairs if id(p) not in dropped]
    while True:  # classes that have lost all their members
        parents = {p["hypernym"] for p in kept}
        useful = [p for p in kept if p["hyponym"] in parents or p["hyponym"] in terms]
        if len(useful) == len(kept):
            return kept
        kept = useful


def _evidence(pair: dict) -> dict:
    evidence = pair["evidence"]
    return evidence[0] if isinstance(evidence, list) else evidence


def _payload(ctx: BuildContext, pair: dict) -> dict:
    evidence = _evidence(pair)
    snippets = [evidence["snippet"]] if evidence.get("snippet") else []
    texts = {chunk.id: chunk.text for chunks in ctx.lang_groups.values() for chunk in chunks}
    for chunk, start, end in ctx.mentions.get(pair["hyponym"], ()):
        if len(snippets) >= max(1, ctx.settings.llm_prompt_evidence_top_k):
            break
        snippets.append(" ".join(texts[chunk][max(0, start - CONTEXT_CHARS) : end + CONTEXT_CHARS].split()))
    numbered = "\n".join(f"{i}. {snippet}" for i, snippet in enumerate(snippets, start=1)) or "None"
    prompt = f"""Candidate edge:
Parent: {pair["hypernym"]}
Child: {pair["hyponym"]}
Meaning of the child: {evidence.get("definition") or "unknown"}

Question:
Is "Parent -> Child" a correct taxonomy edge: is every child a kind, an instance or a subclass of the parent?

Reject:
- merely related concepts
- part-of relations
- reversed direction
- a meaning of the child that does not fit the sentences below

Sentences with the child:
{numbered}

Return JSON with this schema:
{{
  "decision": "accept|reject|reverse|unsure",
  "confidence": 0.0,
  "relation": "is_a|part_of|related|not_taxonomic|unknown",
  "rejection_category": "not_subtype|part_of|attribute|paper_artifact|evaluation_artifact|generic_label|unknown",
  "reason": "short reason"
}}"""
    return {
        "enabled": True,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": prompt}],
    }
