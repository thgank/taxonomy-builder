# Late-Stage LLM Update - 2026-04-11

## Context

Post-fix real-corpus run on the Qwen scientific-paper corpus:

- collection: `a854ebdb-831b-42ed-a216-5deaee73a8b7`
- job: `e5c636a9-3ae8-4651-87c3-6625e99ea133`
- taxonomy version: `9af290ee-01ad-453c-ad08-aa153f1fc0b5`
- detailed report: `reports/quality_runs/qwen-arxiv-postfix-20260411/`

## Observed Result

The taxonomy became much stricter and cleaner than the previous LLM-enabled run, but also much sparser.

Previous broader run:

- `56` edges
- `coverage_candidate_set=0.8158`
- `largest_component_ratio=0.5658`
- `low_score_edge_ratio=0.4821`

Current stricter run:

- `21` edges
- `coverage_candidate_set=0.4328`
- `largest_component_ratio=0.1642`
- `low_score_edge_ratio=0.0952`
- `quality_score_10=3.079`

## Why This Happened

The initial LLM judging stage successfully removed many noisy or non-taxonomic candidates:

- `training -> training tasks`
- `model -> small models`
- `text -> right context`
- `decoder -> decoder attention`
- `data -> data sets`

That is a real quality improvement.

However, some late-stage edges were still added after the initial LLM pass by graph-repair logic:

- `training tasks -> training`
- `training dataset -> training`
- `sentence embeddings -> sentence`
- `unlabeled data -> data`

Precision proxy for the stricter run:

- `generic_label_edge_count=6`
- `low_trust_repair_edge_count=8`
- `repair_without_llm_ratio=1.0`

This means the system reduced early noise, but post-build repair and consolidation stages could still add weak edges without any LLM check.

## Implemented Change

The pipeline now extends LLM judging into late-stage edge acceptance, not only the initial candidate filter.

Implemented behavior:

1. Late-stage repair/consolidation methods are now LLM-eligible:
   - `component_anchor_bridge`
   - `component_bridge`
   - `orphan_safe_link`
   - `connectivity_repair_fallback`
   - `root_consolidation`
   - `orientation_sanity_rewrite`

2. `_accept_new_edges(...)` now:
   - scores late-stage candidates
   - applies LLM judging before final accept/reject
   - preserves LLM reject/accept features in candidate logs
   - emits stage-specific LLM events

3. `build_recovery_quality.py` now routes these stages through the same late-stage acceptance path:
   - `root_consolidation`
   - `connectivity_repair`
   - `coverage_recovery`
   - `coverage_recovery_second_pass`

## Expected Effect

This should prevent the main precision leak where repair logic adds graph-bridging edges that are not valid `is_a` taxonomy relations.

The likely tradeoff is:

- slightly lower connectivity than the old broad run
- higher precision than the current post-fix run
- fewer unreviewed repair edges surviving into final taxonomy

## Remaining Risk

If connectivity collapses too much even after late-stage LLM judging, the next practical lever is:

- add a dedicated late-stage LLM budget/config
- or enable `REPAIR_EDGE_REQUIRE_LLM_ACCEPT=true` for the most aggressive precision-first mode

