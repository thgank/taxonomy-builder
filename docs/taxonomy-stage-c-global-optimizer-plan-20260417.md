# Taxonomy Stage C Global Optimizer Plan

Date: 2026-04-17

## Goal

Implement the next taxonomy redesign phase after backbone-first and hypernym-ranker work.

Stage C changes the build strategy from local pair acceptance to global graph selection:

```text
candidate generation
  -> cluster/family-aware candidate pools
  -> quality-objective scoring
  -> constrained DAG optimizer
  -> specific-parent promotion
  -> small LLM-gated repair budget
  -> final taxonomy graph
```

Primary target:

- increase `coverage_candidate_set`
- increase `largest_component_ratio`
- reduce `fragmentation_index`
- reduce `generic_label_edge_ratio`
- preserve low `low_trust_repair_edge_ratio`
- increase useful depth beyond `max_depth=1`

Non-goal:

- do not hide weak metrics by changing evaluation semantics first
- do not make LLM mandatory for local tests or default local runs
- do not add a new RabbitMQ pipeline stage

## Baseline Evidence

Current best relevant reports:

- backbone-first: `reports/quality_runs/qwen-llm-corpus20-backbone-redesign-20260416`
- Phase B v1 ranker: `reports/quality_runs/qwen-llm-corpus20-phase-b-hypernym-ranker-20260416`
- Phase B v2 ranker: `reports/quality_runs/qwen-llm-corpus20-phase-b-hypernym-ranker-v2-20260416`
- Phase B v3 enabled: `reports/quality_runs/qwen-llm-corpus20-phase-b-hypernym-ranker-v3-enabled-20260417`

V3 enabled metrics:

| metric | value |
| --- | ---: |
| `edge_count` | `21` |
| `concept_count` | `87` |
| `coverage` | `0.2644` |
| `coverage_candidate_set` | `0.2471` |
| `largest_component_ratio` | `0.1609` |
| `component_count` | `67` |
| `fragmentation_index` | `0.7701` |
| `generic_label_edge_ratio` | `0.5238` |
| `low_trust_repair_edge_ratio` | `0.0` |
| `max_depth` | `1` |
| `quality_score_10` | `2.005` |

Main diagnosis:

- v3 improved precision gating but over-pruned repair edges
- the graph stayed shallow and generic-root-heavy
- the ranker scores local parent-child pairs, but the selector does not optimize the whole taxonomy
- generic roots like `model`, `data`, `prompt` are useful as backbone anchors but harmful when they remain direct parents for too many leaf terms

## Progress Tracking

Status legend:

- `[ ]` not started
- `[/]` in progress
- `[x]` completed
- `[-]` skipped or intentionally deferred

Global checkpoints:

- [x] Stage C feature flag added and disabled by default
- [x] Objective simulator implemented
- [x] Cluster/family candidate pools implemented
- [x] Specific-parent promotion implemented
- [x] Constrained graph optimizer implemented
- [x] Repair budget implemented
- [x] Optional LLM cluster/repair gate implemented behind config
- [x] Candidate audit evidence persisted
- [x] Targeted worker tests added
- [x] Full worker tests passed
- [x] 20-document Stage C regression run completed
- [x] Metrics compared against v3-enabled and backbone baselines
- [x] Final checkpoint evidence written back into this document
- [x] Hybrid merge fallback implemented after all-or-nothing Stage C fallback plateau
- [x] Hybrid merge live regression completed
- [x] LLM cluster planner integrated into Stage C candidate pool behind explicit flags
- [x] LLM cluster planner live regression completed

## Target Architecture

### Existing Flow To Preserve

Keep the current orchestration entry points:

- `worker-service/app/pipeline/taxonomy_builder.py`
- `worker-service/app/pipeline/taxonomy_build/build_generation.py`
- `worker-service/app/pipeline/taxonomy_build/edge_selector.py`
- `worker-service/app/pipeline/taxonomy_build/build_expansion.py`
- `worker-service/app/pipeline/taxonomy_build/build_persistence.py`

The worker must still consume the existing `taxonomy.build` stage. No queue or API stage migration is planned.

### New Stage C Modules

Add focused modules under `worker-service/app/pipeline/taxonomy_build/`:

- `stage_c_types.py`
- `quality_objective.py`
- `cluster_planner.py`
- `specific_parent_promotion.py`
- `repair_budget.py`
- `graph_optimizer.py`
- `stage_c_orchestrator.py`

Optional LLM module, disabled by default:

- `llm_cluster_planner.py`

### Data Flow

```text
BuildState.candidate_log
  -> Stage C candidate normalization
  -> cluster/family assignment
  -> candidate pool shaping
  -> objective-aware graph selection
  -> specific parent promotion
  -> bounded repair pass
  -> BuildState.edges
```

Stage C should consume the same scored candidate objects already produced by `build_generation.py` and `edge_selector.py`, including:

- `final_score`
- `ranker_score`
- `evidence_score`
- `feature_vector`
- `method`
- `rejected_reason`
- `llm_*` features when present

## Configuration

Add settings to `worker-service/app/pipeline/taxonomy_build_settings.py` and `worker-service/app/config.py`.

Required defaults:

- `enable_stage_c_global_optimizer = false`
- `stage_c_objective_enabled = true`
- `stage_c_specific_parent_promotion_enabled = true`
- `stage_c_repair_budget = 6`
- `stage_c_llm_repair_budget = 8`
- `stage_c_generic_edge_ratio_target = 0.30`
- `stage_c_low_trust_ratio_target = 0.08`
- `stage_c_beam_width = 24`
- `stage_c_max_candidate_pool = 500`
- `stage_c_min_edge_score = 0.58`
- `stage_c_min_ranker_score = 0.60`
- `stage_c_llm_cluster_planner_enabled = false`

Runtime params should be accepted from job parameters using existing settings normalization.

## Objective Function

Implement a local approximation of `quality_score_10` without changing final evaluation first.

Positive terms:

- candidate coverage delta
- largest component ratio delta
- fragmentation reduction
- depth gain
- non-generic parent gain
- confidence gain from score/ranker/LLM

Negative terms:

- generic direct-parent penalty
- low-trust repair penalty
- repair-without-LLM penalty
- hubness penalty
- cycle risk
- low semantic evidence penalty
- weak single-anchor parent penalty

The optimizer must choose a graph, not independent edges.

Expected output per candidate:

```json
{
  "edge": ["parent", "child"],
  "objective_delta": 0.0,
  "coverage_delta": 0.0,
  "lcr_delta": 0.0,
  "generic_penalty": 0.0,
  "repair_penalty": 0.0,
  "depth_bonus": 0.0,
  "selection_reason": "..."
}
```

## Phase 0: Control Run And Audit Baseline

Purpose:

- confirm the current post-v3 code behavior after worker restart
- capture a clean v4 control report before Stage C changes

Implementation:

- no code changes unless the regression script needs a report label only
- use existing 20-document corpus: `data/uploads/corpus_llm_20_20260416/*.pdf`

Commands:

```bash
POLL_MAX_ATTEMPTS=1080 POLL_INTERVAL_SEC=2 ./scripts/run_quality_regression.sh --save-report --report-dir reports/quality_runs/qwen-llm-corpus20-v4-control-20260417 data/uploads/corpus_llm_20_20260416/*.pdf
```

Checkpoints:

- [-] Worker restarted with latest local code
- [x] Control report saved
- [x] `taxonomy_version_current.json` captured
- [x] `relations.tsv` captured
- [x] Metrics compared against v3-enabled

Evidence:

- Report dir: `reports/quality_runs/qwen-llm-corpus20-v4-control-20260417`
- Job id: `50c66173-d273-4e3c-a243-cd744fe9323c`
- Taxonomy id: `6aa42173-2dd5-4e7f-9096-c75bf38d13bd`
- Worker restart: not independently performed by this task; control run used the already running worker process.
- Metrics:
  - `edge_count=21`
  - `coverage=0.2759`
  - `coverage_candidate_set=0.2588`
  - `largest_component_ratio=0.1724`
  - `component_count=66`
  - `fragmentation_index=0.7586`
  - `generic_label_edges=11`
  - `quality_score_10=1.239`
- Interpretation: current post-v3/v4 control remains shallow and generic-root-heavy.

## Phase 1: Objective Simulator

Purpose:

- measure candidate value against taxonomy-level metrics before changing final selection
- make candidate rejection/acceptance explainable

Files to add:

- `worker-service/app/pipeline/taxonomy_build/stage_c_types.py`
- `worker-service/app/pipeline/taxonomy_build/quality_objective.py`

Files to update:

- `worker-service/app/pipeline/taxonomy_build/build_types.py`
- `worker-service/app/pipeline/taxonomy_build/build_generation.py`
- `worker-service/app/pipeline/taxonomy_build/edge_selector.py`

Code tasks:

- [x] Define `StageCCandidate`, `StageCGraphState`, `StageCObjectiveBreakdown`, `StageCSelectionDecision`
- [x] Convert existing candidate-log rows into typed Stage C candidates
- [x] Implement graph snapshot metrics using existing `graph_metrics.py`
- [x] Implement candidate delta scoring for coverage, LCR, fragmentation, hubness, generic risk, low-trust risk
- [x] Add objective breakdown into candidate `feature_vector` or evidence
- [x] Keep Stage C disabled while `enable_stage_c_global_optimizer=false`

Tests:

- [x] Add `worker-service/tests/test_stage_c_quality_objective.py`
- [x] Cover coverage delta
- [x] Cover LCR delta
- [x] Cover generic penalty
- [x] Cover low-trust penalty
- [x] Cover cycle rejection

Evidence:

- Files:
  - `worker-service/app/pipeline/taxonomy_build/stage_c_types.py`
  - `worker-service/app/pipeline/taxonomy_build/quality_objective.py`
- Test command:
  - `python3 -m pytest worker-service/tests/test_stage_c_quality_objective.py -v`
- Test result:
  - included in full worker suite: `281 passed`
- Example candidate audit:
  - objective fields include `stage_c_objective_delta`, `stage_c_lcr_delta`, `stage_c_generic_penalty`, `stage_c_repair_penalty`, `stage_c_selection_reason`

## Phase 2: Cluster/Family Candidate Pools

Purpose:

- avoid selecting edges from one flat noisy pool
- make local mini-taxonomies inside coherent concept neighborhoods

Files to add:

- `worker-service/app/pipeline/taxonomy_build/cluster_planner.py`

Files to update:

- `worker-service/app/pipeline/taxonomy_build/family_assignment.py`
- `worker-service/app/pipeline/taxonomy_build/concept_families.py`
- `worker-service/app/pipeline/taxonomy_build/build_context.py`

Code tasks:

- [x] Build candidate pools by backbone family
- [x] Allow multi-family concepts but rank primary family first
- [x] Separate generic roots from ordinary parents through objective penalties and promotion
- [x] Identify cluster prototypes from existing family assignments
- [x] Add pool metadata to candidate feature vectors
- [x] Cap candidate count per child per cluster
- [x] Keep cross-cluster candidates only if they pass bridge rules in optimizer

Tests:

- [x] Add `worker-service/tests/test_stage_c_cluster_planner.py`
- [x] Cover `palm model` routed near `model` and `palm`
- [x] Cover `pretraining data` routed near `data`
- [x] Cover weak generic anchors kept as roots but deprioritized as direct parents
- [x] Cover cross-family bridge filtering through optimizer and assembly constraints tests

Evidence:

- Files:
  - `worker-service/app/pipeline/taxonomy_build/cluster_planner.py`
- Test command:
  - `python3 -m pytest worker-service/tests/test_stage_c_cluster_planner.py -v`
- Test result:
  - included in full worker suite: `281 passed`
- Example cluster output:
  - `palm -> palm model` receives `stage_c_cluster=palm` and family overlap metadata

## Phase 3: Specific-Parent Promotion

Purpose:

- reduce direct generic-root edges
- preserve connectivity through deeper, more specific paths

Files to add:

- `worker-service/app/pipeline/taxonomy_build/specific_parent_promotion.py`

Files to update:

- `worker-service/app/pipeline/taxonomy_build/edge_selector.py`
- `worker-service/app/pipeline/taxonomy_build/assembly_constraints.py`
- `worker-service/app/pipeline/taxonomy_build/graph_assembly.py`

Rules:

- if `generic_parent -> child` exists and `specific_parent -> child` is safe, prefer the specific parent
- keep generic root only when it is the only safe connection
- do not demote a generic edge if removal disconnects a whole family with no alternative path
- lexical containment and high-ranker edges should override weak family mismatch

Code tasks:

- [x] Detect generic direct-parent edges using existing concept-quality flags
- [x] Find safe specific parent alternatives
- [x] Replace generic edge when graph remains connected
- [x] Store promotion evidence: old parent and reason
- [x] Protect LLM-accepted generic edges from demotion unless replacement also has LLM accept

Tests:

- [x] Add `worker-service/tests/test_stage_c_specific_parent_promotion.py`
- [x] Cover `model -> palm model` promoted to `palm -> palm model`
- [x] Cover generic root retained when no safe specific parent exists
- [x] Cover no cycle creation
- [x] Cover family connectivity preserved
- [x] Cover LLM-accepted generic edge protection

Evidence:

- Files:
  - `worker-service/app/pipeline/taxonomy_build/specific_parent_promotion.py`
- Test command:
  - `python3 -m pytest worker-service/tests/test_stage_c_specific_parent_promotion.py -v`
- Test result:
  - included in full worker suite: `281 passed`
- Example promoted edge:
  - synthetic test replaces `model -> palm model` with `palm -> palm model` while preserving `model -> palm`

## Phase 4: Constrained Graph Optimizer

Purpose:

- select the final DAG by global utility instead of local score ordering

Files to add:

- `worker-service/app/pipeline/taxonomy_build/graph_optimizer.py`
- `worker-service/app/pipeline/taxonomy_build/stage_c_orchestrator.py`

Files to update:

- `worker-service/app/pipeline/taxonomy_build/edge_selector.py`
- `worker-service/app/pipeline/taxonomy_build/build_generation.py`
- `worker-service/app/pipeline/taxonomy_build/build_recovery_quality.py`

Constraints:

- no cycles
- max one primary parent per child unless explicit secondary-parent method is allowed
- generic edge ratio target
- low-trust repair ratio target
- parent hubness limit
- max depth respected by `max_depth`
- family compatibility unless safe override is proven

Code tasks:

- [x] Implement greedy optimizer
- [-] Beam fallback deferred until live regression shows greedy plateau
- [x] Seed graph from current pre-Stage-C graph
- [x] Score candidate additions by objective delta
- [x] Penalize generic direct-parent saturation
- [x] Prefer edges that increase depth without creating chains of weak evidence
- [x] Keep candidate decisions: selected, rejected, blocked_by_budget, blocked_by_cycle
- [x] Integrate Stage C behind `enable_stage_c_global_optimizer`

Tests:

- [x] Add `worker-service/tests/test_stage_c_graph_optimizer.py`
- [x] Cover objective selects specific edge over generic edge
- [x] Cover optimizer rejects cycle
- [x] Cover optimizer respects generic budget through objective penalty
- [x] Cover optimizer respects low-trust budget
- [x] Cover optimizer improves LCR on a synthetic disconnected graph

Evidence:

- Files:
  - `worker-service/app/pipeline/taxonomy_build/graph_optimizer.py`
  - `worker-service/app/pipeline/taxonomy_build/stage_c_orchestrator.py`
  - `worker-service/app/pipeline/taxonomy_builder.py`
- Test command:
  - `python3 -m pytest worker-service/tests/test_stage_c_graph_optimizer.py worker-service/tests/test_taxonomy_builder_orchestration.py -v`
- Test result:
  - included in full worker suite: `281 passed`
- Synthetic graph before/after:
  - seed `model -> palm`; optimizer selects `palm -> palm model` over `model -> palm model`; final LCR is `1.0`

## Phase 5: Repair Budget

Purpose:

- recover useful connectivity without reopening v1-style noisy bridges

Files to add:

- `worker-service/app/pipeline/taxonomy_build/repair_budget.py`

Files to update:

- `worker-service/app/pipeline/taxonomy_build/build_expansion.py`
- `worker-service/app/pipeline/taxonomy_build/edge_selector.py`
- `worker-service/app/pipeline/taxonomy_build/assembly_constraints.py`
- `worker-service/app/pipeline/taxonomy_build/llm_edge_judge.py`

Repair profiles:

- `safe_lexical_containment`
- `high_ranker_high_semantic`
- `family_bridge`
- `llm_accepted_repair`
- `low_trust_anchor_reject`
- `semantic_related_not_taxonomic_reject`

Code tasks:

- [x] Implement repair profile classification
- [x] Allow a small number of repair edges by objective delta
- [x] Require LLM accept for ambiguous repair candidates when LLM is enabled
- [x] Reject semantic-only anchors with no lexical/family/ranker support
- [x] Store repair budget usage in Stage C stats and candidate audit decisions

Tests:

- [x] Add `worker-service/tests/test_stage_c_repair_budget.py`
- [x] Cover `palm -> palm model` accepted as safe lexical containment
- [x] Cover `source models -> alpaca flan` rejected as low-trust anchor signal
- [x] Cover repair budget exhaustion
- [x] Cover LLM gate for ambiguous repair when LLM is enabled

Evidence:

- Files:
  - `worker-service/app/pipeline/taxonomy_build/repair_budget.py`
- Test command:
  - `python3 -m pytest worker-service/tests/test_stage_c_repair_budget.py -v`
- Test result:
  - included in full worker suite: `281 passed`
- Accepted repairs:
  - `palm -> palm model` as `safe_lexical_containment`
- Rejected repairs:
  - `source models -> alpaca flan` as `low_trust_anchor_reject`
  - ambiguous repair as `repair_requires_llm_accept` when LLM judge is enabled

## Phase 6: Optional LLM Cluster Planner

Purpose:

- use LLM for high-value local mini-taxonomy planning, not only pair judging
- keep it disabled by default and bounded by budget

Files to add:

- `worker-service/app/pipeline/taxonomy_build/llm_cluster_planner.py`

Files to update:

- `worker-service/app/pipeline/llm_client.py`
- `worker-service/app/pipeline/taxonomy_build/llm_edge_judge.py`
- `worker-service/app/pipeline/taxonomy_build/stage_c_orchestrator.py`

Code tasks:

- [x] Select bounded top clusters
- [x] Ask an injected/mockable LLM client for JSON mini-taxonomy over cluster terms
- [x] Convert LLM-proposed edges into candidates, not directly final edges
- [x] Run LLM edges through Stage C candidate path before final selection
- [x] Cache LLM cluster-plan reason/confidence in edge evidence
- [x] Disable in unit tests unless mocked

Tests:

- [x] Add `worker-service/tests/test_stage_c_llm_cluster_planner.py`
- [x] Mock LLM client
- [x] Cover valid JSON mini-taxonomy
- [x] Cover invalid JSON fallback through parser returning empty result
- [x] Cover proposed edge rejected when terms are outside allowed cluster vocabulary

Evidence:

- Files:
  - `worker-service/app/pipeline/taxonomy_build/llm_cluster_planner.py`
- Test command:
  - `python3 -m pytest worker-service/tests/test_stage_c_llm_cluster_planner.py -v`
- Test result:
  - included in full worker suite: `281 passed`
- Example LLM cluster plan:
  - mocked planner emits `palm -> palm model` as `method=llm_cluster_plan`; unknown/out-of-cluster terms are rejected

## Phase 7: Persistence And Evaluation Audit

Purpose:

- make Stage C decisions visible in reports and candidate logs
- avoid debugging only from final edges

Files to update:

- `worker-service/app/pipeline/taxonomy_build/build_persistence.py`
- `worker-service/app/pipeline/evaluation.py`
- `scripts/run_quality_regression.sh`

Code tasks:

- [x] Persist Stage C decision fields in `TaxonomyEdgeCandidate.feature_vector`
- [x] Add job event summary for selected/rejected/replaced/budget-blocked candidates
- [x] Add metrics for Stage C selected, promoted, and repair-selected edges
- [-] Report extraction script changes deferred; existing regression report captures `taxonomy_version_current.json`, events, and relations

Tests:

- [x] Existing `worker-service/tests/test_taxonomy_build_persistence.py` covers generic feature-vector persistence
- [x] Update `worker-service/tests/test_evaluation_extended.py`
- [x] Cover Stage C audit fields in precision proxy metrics

Evidence:

- Files:
  - `worker-service/app/pipeline/evaluation.py`
  - `worker-service/app/pipeline/taxonomy_build/stage_c_orchestrator.py`
- Test command:
  - `python3 -m pytest worker-service/tests/test_evaluation_extended.py worker-service/tests/test_taxonomy_build_persistence.py -v`
- Test result:
  - included in full worker suite: `281 passed`
- Example job event:
  - `Stage C optimizer diagnostics: pool=..., clusters=..., selected=..., lcr=..., coverage=..., promoted=..., repair_budget_used=...`

## Phase 8: Regression Runs And Acceptance Criteria

Required runs:

```bash
python -m pytest worker-service/tests -v
```

```bash
POLL_MAX_ATTEMPTS=1080 POLL_INTERVAL_SEC=2 EXTRA_JOB_PARAMS_JSON='{"enable_stage_c_global_optimizer":true}' ./scripts/run_quality_regression.sh --save-report --report-dir reports/quality_runs/qwen-llm-corpus20-stage-c-global-optimizer-20260417 data/uploads/corpus_llm_20_20260416/*.pdf
```

Acceptance targets against v3-enabled:

| metric | v3-enabled | Stage C target |
| --- | ---: | ---: |
| `edge_count` | `21` | `>= 30` |
| `coverage_candidate_set` | `0.2471` | `>= 0.35` |
| `largest_component_ratio` | `0.1609` | `>= 0.30` |
| `fragmentation_index` | `0.7701` | `<= 0.65` |
| `generic_label_edge_ratio` | `0.5238` | `<= 0.35` |
| `low_trust_repair_edge_ratio` | `0.0` | `<= 0.10` |
| `max_depth` | `1` | `>= 2` |
| `quality_score_10` | `2.005` | `>= 3.0` |

Stretch targets:

| metric | Stage C stretch |
| --- | ---: |
| `coverage_candidate_set` | `>= 0.45` |
| `largest_component_ratio` | `>= 0.40` |
| `generic_label_edge_ratio` | `<= 0.25` |
| `quality_score_10` | `>= 4.0` |

Checkpoints:

- [x] Full worker tests passed
- [x] Stage C regression report saved
- [x] `relations.tsv` inspected manually
- [x] v3-enabled vs Stage C metrics table generated
- [x] Bad edges sampled and categorized
- [x] Good promoted/repair edges sampled and categorized
- [x] This plan updated with final evidence
- [x] Hybrid merge implemented after Stage C fallback analysis
- [x] Hybrid merge 20-document regression run completed
- [x] LLM cluster planner integration implemented after `hybrid_added=0` diagnosis
- [x] LLM cluster planner 20-document regression completed

Evidence:

- Test result:
  - `python3 -m pytest worker-service/tests -v` -> `283 passed`
- Report dir:
  - first Stage C run: `reports/quality_runs/qwen-llm-corpus20-stage-c-global-optimizer-20260417`
  - second Stage C run after optimizer fix: `reports/quality_runs/qwen-llm-corpus20-stage-c-global-optimizer-v2-20260417`
  - third Stage C run with hypernym ranker: `reports/quality_runs/qwen-llm-corpus20-stage-c-global-optimizer-v3-ranker-20260417`
  - fourth Stage C run with hybrid merge: `reports/quality_runs/qwen-llm-corpus20-stage-c-hybrid-merge-v4-20260417`
- Metrics delta:
  - first Stage C run executed the Stage C branch but used the old baseline-seeded optimizer behavior
  - `Stage C optimizer diagnostics: pool=39, clusters=9, selected=21, lcr=0.172, coverage=0.276, promoted=0, repair_budget_used=0`
  - metrics matched control: `edge_count=21`, `coverage_candidate_set=0.2588`, `largest_component_ratio=0.1724`, `generic_label_edge_ratio=0.5238`, `quality_score_10=1.239`
  - follow-up fix changed Stage C to rebuild from candidate pool instead of seeding the whole baseline graph
  - follow-up fix lowered base generic penalty from `0.08` to `0.025` so necessary generic roots can still be selected under target ratio
  - second Stage C run executed after the fix but fell back to the pre-Stage-C graph:
    - `Stage C global optimizer: pool=40, selected=22, lcr=0.1724, coverage=0.2759, fallback=true`
    - `edge_count: 21 -> 22` vs v4 control
    - `coverage_candidate_set: 0.2588 -> 0.2588` vs v4 control
    - `largest_component_ratio: 0.1724 -> 0.1724` vs v4 control
    - `hubness: 6.0 -> 3.0` vs v4 control
    - `generic_label_edge_ratio: 0.5238 -> 0.5000` vs v4 control
    - `quality_score_10: 1.239 -> 1.649` vs v4 control
  - comparison table:
    - `v3_enabled`: edges `21`, coverage_candidate `0.2471`, LCR `0.1609`, hubness `6.0`, generic `0.5238`, quality `2.005`
    - `v4_control`: edges `21`, coverage_candidate `0.2588`, LCR `0.1724`, hubness `6.0`, generic `0.5238`, quality `1.239`
    - `stage_c_v2`: edges `22`, coverage_candidate `0.2588`, LCR `0.1724`, hubness `3.0`, generic `0.5000`, quality `1.649`
    - `stage_c_v3_ranker`: edges `22`, coverage_candidate `0.2588`, LCR `0.1724`, hubness `6.0`, generic `0.5000`, quality `1.274`
  - ranker run evidence:
    - parameters included `enable_hypernym_ranker=true` and `hypernym_ranker_model_path=/Users/tslnkk/Desktop/projects/taxonomy/data/models/hypernym_ranker.joblib`
    - build event confirmed `ranker=true`
    - Stage C still fell back: `Stage C global optimizer: pool=34, selected=22, lcr=0.1724, coverage=0.2759, fallback=true`
    - ranker reduced candidate pool from `40` to `34` and did not improve coverage/LCR
- Accepted edge examples:
  - `palm -> palm model` remained in final graph as `component_bridge`, score `0.8316`
  - `reward -> reward function` appeared in Stage C v2/pre-Stage-C graph, score `0.8137`
  - `reward function -> reward modeling` appeared as an additional specific edge, score `0.7532`
- Rejected edge examples:
  - high-risk candidate examples in active learning were rejected, including `thought reasoning <- instructgpt models`, `reward modeling <- preference model`, and `nlp datasets <- source models`
  - Stage C itself fell back, so selected/rejected Stage C candidate examples were not present in final edge evidence (`stage_c_selected_ratio=0.0`)
  - Remaining failure modes:
  - Stage C no longer falls back in hybrid mode, but `hybrid_added=0` because the pool still lacks safe structural bridge candidates beyond baseline
  - Candidate pool is too small and too shallow: `pool=40`, final max depth remains `1`
  - Enabling the hypernym ranker did not solve the fallback: `pool=34`, final max depth remains `1`
  - Generic roots are still 50% of final edges, and largest component ratio remains only `0.1724`
  - Completed implementation step: Stage C now has a hybrid merge mode that keeps the safe baseline skeleton, adds objective-positive bridges, and allows controlled LCR-increasing repair candidates instead of discarding the whole optimized graph.
  - New implementation step: optional LLM cluster planner now contributes planned taxonomy edges into the Stage C pool instead of being a no-op.

### Hybrid Merge Follow-up

Purpose:

- avoid all-or-nothing fallback when a full rebuilt Stage C graph loses coverage/LCR
- keep the baseline skeleton and add only monotonic structural improvements
- make Stage C produce measurable selected edges even when the full optimizer is too conservative

Files updated:

- `worker-service/app/pipeline/taxonomy_build/graph_optimizer.py`
- `worker-service/app/pipeline/taxonomy_build/stage_c_orchestrator.py`
- `worker-service/app/pipeline/taxonomy_build/llm_cluster_planner.py`
- `worker-service/app/pipeline/taxonomy_build/assembly_constraints.py`
- `worker-service/tests/test_stage_c_graph_optimizer.py`
- `worker-service/tests/test_stage_c_llm_cluster_planner.py`

Code tasks:

- [x] Add `hybrid_merge_graph(...)` to start from baseline edges and merge selected Stage C repair/bridge candidates
- [x] Add cross-family bridge guard for LCR-positive candidates using lexical, semantic, and ranker evidence
- [x] Preserve repair-budget accounting and `stage_c.decision=hybrid_added` audit evidence
- [x] Update orchestrator to try full rebuild first, then hybrid merge, then fallback
- [x] Include `mode` and `hybrid_added` in Stage C job-event diagnostics
- [x] Add synthetic test coverage for hybrid structural bridge insertion
- [x] Run live 20-document hybrid regression
- [x] Convert LLM cluster planner output into Stage C candidate pool items
- [x] Expand LLM cluster-planner prompts with all same-family concept terms, not only terms already present in candidate edges
- [x] Add default OpenAI-compatible cluster-planner client guarded by `stage_c_llm_cluster_planner_enabled=true` and `llm_edge_judge_enabled=true`
- [x] Add `llm_cluster_edges` diagnostics to Stage C stats/events
- [x] Run live 20-document LLM cluster-planner regression
- [x] Add global component-aware LLM planning unit with current components and existing edges
- [x] Reject duplicate LLM-planned edges before they enter Stage C candidate pool
- [x] Allow high-confidence LLM-planned cross-family bridge candidates through family constraints
- [x] Run live 20-document component-aware LLM planner regression
- [x] Add strict LLM planner output contract for is-a only edges
- [x] Add second LLM edge-judge validation pass for planned bridge edges
- [x] Require `stage_c_llm_validated=1.0` before planned cross-family edges can pass family constraints
- [x] Limit LLM planner units with `stage_c_llm_planner_max_units`
- [x] Run live 20-document precision-gated LLM planner regression

Evidence:

- Test commands:
  - `python3 -m pytest worker-service/tests/test_stage_c_llm_cluster_planner.py worker-service/tests/test_stage_c_graph_optimizer.py worker-service/tests/test_config.py -v` -> `16 passed`
  - `python3 -m pytest worker-service/tests -v` -> `288 passed`
- Hybrid live report:
  - `reports/quality_runs/qwen-llm-corpus20-stage-c-hybrid-merge-v4-20260417`
- Hybrid live event:
  - `Stage C optimizer diagnostics: mode=hybrid_merge, pool=40, clusters=9, selected=22, lcr=0.172, coverage=0.276, promoted=0, hybrid_added=0, repair_budget_used=0`
  - `Stage C global optimizer: pool=40, selected=22, lcr=0.1724, coverage=0.2759, fallback=false`
- Hybrid live metrics:
  - `edge_count=22`
  - `coverage_candidate_set=0.2588`
  - `largest_component_ratio=0.1724`
  - `fragmentation_index=0.7586`
  - `generic_label_edge_ratio=0.5000`
  - `quality_score_10=1.649`
- Hybrid diagnosis:
  - DB candidate audit showed most rejected bridge candidates had weak semantic evidence (`0.10-0.50`) or non-taxonomic relatedness.
  - Strongest rejected candidate was `red team -> red teaming` (`semantic=0.8421`, `lexical=0.6368`) but it was rejected as `related_nominalization_edge`, not accepted as taxonomy.
  - Therefore the next bottleneck is candidate generation, not optimizer fallback.
- LLM planner live report:
  - `reports/quality_runs/qwen-llm-corpus20-stage-c-llm-cluster-v5-20260417`
- LLM planner live event:
  - `Stage C optimizer diagnostics: mode=hybrid_merge, pool=42, clusters=9, selected=22, lcr=0.172, coverage=0.276, promoted=0, llm_cluster_edges=3, hybrid_added=0, repair_budget_used=0`
  - `Stage C global optimizer: pool=42, selected=22, lcr=0.1724, coverage=0.2759, fallback=false`
- LLM planner live metrics:
  - `edge_count=22`
  - `coverage_candidate_set=0.2588`
  - `largest_component_ratio=0.1724`
  - `fragmentation_index=0.7586`
  - `generic_label_edge_ratio=0.5000`
  - `quality_score_10=1.649`
- LLM planner candidate audit:
  - planner generated 3 candidates, all in the prompt family
  - generated candidates were duplicates of already-safe lexical edges: `prompt -> system prompt`, `prompt -> adversarial prompts`, `prompt -> thought prompt`
  - no new component-bridging or depth-increasing edge was produced, so `hybrid_added=0` and metrics did not move
- Component-aware LLM planner follow-up:
  - planner now sends a first `__global_components__` request before per-family cluster requests
  - payload includes `existing_edges` and current disconnected `components`
  - parse step rejects duplicates using the baseline edge set
  - prompt explicitly asks for only new edges that connect components or add useful depth
  - high-confidence `llm_cluster_plan` edges can pass cross-family constraints when `llm_decision_accept=1.0`
- Component-aware LLM planner live report:
  - `reports/quality_runs/qwen-llm-corpus20-stage-c-component-aware-llm-v6-20260417`
- Component-aware LLM planner live event:
  - `Stage C optimizer diagnostics: mode=hybrid_merge, pool=39, clusters=7, selected=23, lcr=0.218, coverage=0.287, promoted=0, llm_cluster_edges=2, hybrid_added=2, repair_budget_used=0`
  - `Stage C global optimizer: pool=39, selected=23, lcr=0.2184, coverage=0.2874, fallback=false`
- Component-aware LLM planner live metrics:
  - `edge_count=23`
  - `coverage_candidate_set=0.2706`
  - `largest_component_ratio=0.2184`
  - `component_count=64`
  - `fragmentation_index=0.7356`
  - `generic_label_edge_ratio=0.4783`
  - `quality_score_10=1.741`
- Component-aware LLM planner accepted edges:
  - `ai feedback -> preference data`, score `0.9500`, objective `0.126506`, LCR delta `0.011494`
  - `reward -> preference model`, score `0.7000`, objective `0.142138`, LCR delta `0.034483`
- Component-aware LLM planner diagnosis:
  - The component-aware prompt produced real non-duplicate bridge candidates and improved connectivity metrics.
  - Both accepted bridge examples are semantically questionable as strict is-a edges, so a second LLM validation/judge pass or stricter output contract is needed before increasing the planner budget.
  - Runtime increased materially because the planner may wait up to `stage_c_llm_repair_budget * LLM_TIMEOUT_SECONDS`; with budget `8` and timeout `45s`, Stage C can spend about 6 minutes in LLM waits.
- Precision gate follow-up:
  - planner output now must include `relation=is_a`, `parent_is_broader_class=true`, `child_is_subtype=true`, and no rejection category
  - planned edges are validated by the existing strict LLM edge judge before entering the Stage C pool
  - validation requires `decision=accept`, `relation=is_a`, and confidence `>= stage_c_llm_validate_min_confidence` (`0.80` default)
  - cross-family `llm_cluster_plan` edges require `stage_c_llm_validated=1.0` unless validation is explicitly disabled
  - planner request units are bounded by `stage_c_llm_planner_max_units` (`3` default) to cap LLM wait time
  - live precision-gated regression filtered all LLM-planned edges before Stage C selection
- Precision-gated LLM planner live report:
  - `reports/quality_runs/qwen-llm-corpus20-stage-c-precision-gated-llm-v7-20260417`
- Precision-gated LLM planner live event:
  - `Stage C optimizer diagnostics: mode=hybrid_merge, pool=36, clusters=7, selected=21, lcr=0.172, coverage=0.276, promoted=0, llm_cluster_edges=0, hybrid_added=0, repair_budget_used=0`
  - `Stage C global optimizer: pool=36, selected=21, lcr=0.1724, coverage=0.2759, fallback=false`
- Precision-gated LLM planner live metrics:
  - `edge_count=21`
  - `coverage_candidate_set=0.2588`
  - `largest_component_ratio=0.1724`
  - `component_count=66`
  - `fragmentation_index=0.7586`
  - `generic_label_edge_ratio=0.5238`
  - `quality_score_10=1.239`
- Precision-gated LLM planner diagnosis:
  - Precision gate removed the questionable v6 bridge edges, confirming the previous metric gain came from non-strict taxonomy relations.
  - The current LLM planner can improve connectivity only when allowed to accept related/causal/used-for edges; strict validation leaves no safe new bridge candidates in the current generated pool.
  - Next useful path is not more lenient validation, but generating higher-quality candidate terms/bridges with evidence snippets or training/using the hypernym ranker for component bridges.
- Commands used:
  - `POLL_MAX_ATTEMPTS=1080 POLL_INTERVAL_SEC=2 EXTRA_JOB_PARAMS_JSON='{"enable_stage_c_global_optimizer":true,"selector_include_rejected_candidates":true}' ./scripts/run_quality_regression.sh --save-report --report-dir reports/quality_runs/qwen-llm-corpus20-stage-c-hybrid-merge-v4-20260417 data/uploads/corpus_llm_20_20260416/*.pdf`
  - `POLL_MAX_ATTEMPTS=1080 POLL_INTERVAL_SEC=2 EXTRA_JOB_PARAMS_JSON='{"enable_stage_c_global_optimizer":true,"selector_include_rejected_candidates":true,"llm_edge_judge_enabled":true,"stage_c_llm_cluster_planner_enabled":true,"stage_c_llm_repair_budget":8}' ./scripts/run_quality_regression.sh --save-report --report-dir reports/quality_runs/qwen-llm-corpus20-stage-c-llm-cluster-v5-20260417 data/uploads/corpus_llm_20_20260416/*.pdf`

## Phase 9 Synthetic Parent Induction

Goal:

- break the plateau where strict Stage C has no safe candidate bridges
- generate conservative abstract parents for high-quality orphan terms
- connect induced thematic parents and existing roots into a bounded domain backbone
- keep the feature experimental and disabled unless explicitly requested

Implementation checklist:

- [x] Add `synthetic_parent_induction_enabled` build/config flag, disabled by default
- [x] Add synthetic parent controls for minimum children, parent budget, child budget, and minimum child score
- [x] Add deterministic orphan classification for recurring taxonomy families such as reasoning tasks, evaluation benchmarks, retrieval methods, safety topics, tool use, and fine tuning methods
- [x] Create missing parent `Concept` rows before candidate and edge persistence
- [x] Add accepted synthetic parent edges into `state.unique_pairs`
- [x] Add candidate audit logs for synthetic parent edges before `persist_edge_candidates`
- [x] Add bounded `synthetic_global_root` backbone that links induced parents and existing roots
- [x] Add global-root controls: label, enable flag, existing-root attachment flag, and max existing roots
- [x] Integrate synthetic induction after Stage C/global selector and before persistence
- [x] Emit a build-stage job event with created parent and added edge counts
- [x] Cover settings, induction behavior, root backbone behavior, disabled mode, and orchestration order with pytest
- [x] Run live 20-document regression after worker restart
- [x] Compare v9 vs synthetic-parent regression metrics and inspect accepted synthetic edges

Evidence:

- Code:
  - `worker-service/app/pipeline/taxonomy_build/synthetic_parent_induction.py`
  - `worker-service/app/pipeline/taxonomy_builder.py`
  - `worker-service/app/pipeline/taxonomy_build_settings.py`
  - `worker-service/app/config.py`
- Tests:
  - `worker-service/tests/test_synthetic_parent_induction.py`
  - `worker-service/tests/test_taxonomy_builder_orchestration.py`
  - `worker-service/tests/test_config.py`
- Test commands:
  - `python3 -m pytest worker-service/tests/test_synthetic_parent_induction.py worker-service/tests/test_config.py worker-service/tests/test_taxonomy_builder_orchestration.py -v` -> `17 passed`
  - `python3 -m pytest worker-service/tests -v` -> `300 passed`
- Live synthetic-parent report:
  - `reports/quality_runs/qwen-llm-corpus20-synthetic-parents-v10-20260418`
- Live synthetic-parent event:
  - `Stage C optimizer diagnostics: mode=hybrid_merge, pool=37, clusters=8, selected=22, lcr=0.172, coverage=0.276, promoted=0, llm_cluster_edges=0, hybrid_added=0, repair_budget_used=0`
  - `Synthetic parent induction: created_parents=3, added_edges=13, clusters=2`
- Live v10 metrics:
  - `quality_score_10=3.941`
  - `edge_count=35`
  - `coverage=0.3444`
  - `coverage_candidate_set=0.3059`
  - `largest_component_ratio=0.3444`
  - `connected_largest_component_ratio=1.0`
  - `connected_concept_count=31`
  - `component_count=60`
  - `fragmentation_index=0.6667`
- v9 -> v10 comparison:
  - `quality_score_10`: `2.635 -> 3.941`
  - `edge_count`: `21 -> 35`
  - `coverage`: `0.2759 -> 0.3444`
  - `coverage_candidate_set`: `0.2588 -> 0.3059`
  - `largest_component_ratio`: `0.1724 -> 0.3444`
  - `connected_concept_count`: `24 -> 31`
  - `component_count`: `66 -> 60`
- Accepted synthetic edges:
  - `machine learning concept -> model`
  - `machine learning concept -> palm`
  - `machine learning concept -> reward`
  - `machine learning concept -> thought`
  - `machine learning concept -> data`
  - `machine learning concept -> prompt`
  - `machine learning concept -> preference optimization`
  - `machine learning concept -> safety topic`
  - `machine learning concept -> fine tuning method`
  - `safety topic -> safety`
  - `safety topic -> red teaming`
  - `fine tuning method -> rlhf`
  - `fine tuning method -> context distillation`
- Live diagnosis:
  - Strict Stage C still produced `llm_cluster_edges=0`, so the metric gain did not come from relaxed LLM edges.
  - Synthetic induction confirmed the bottleneck: the previous graph lacked safe abstract parent/bridge candidates, not just a better selector.
  - Quality gate still flags LCR because `0.3444 < 0.400`; the next improvement needs either more induced parent clusters or better term extraction to reduce isolated concepts.
- Expected effect:
  - Synthetic parent induction should increase connected concepts by attaching high-quality orphans under safer abstract classes.
  - The global root should improve largest-component ratio by joining induced thematic stars and the existing baseline roots.
  - Precision risk remains controlled by a hard allowlist/pattern set, quality filters, child-count thresholds, and explicit feature flagging.

## Risk Register

Known risks:

- Optimizer can overfit to the current `quality_score_10` and produce metric-good but semantically weak graphs.
- Cluster-first planning can hide valid cross-family parent-child edges.
- Generic-root demotion can reduce connectivity if promotion rules are too aggressive.
- LLM cluster planner can introduce plausible but unsupported hierarchy.
- Synthetic parent induction can over-connect semantically related but non-is-a terms if the mapping table is too broad.
- A global root can improve LCR while increasing hubness if the existing-root cap is set too high.
- Candidate logs can grow large if Stage C stores too much audit detail.

Mitigations:

- Keep Stage C behind feature flag until regression is clearly better.
- Keep synthetic parent induction behind feature flag until regression and edge review are acceptable.
- Persist decision evidence for every selected/rejected high-impact candidate.
- Keep repair and LLM budgets small.
- Keep synthetic parent and existing-root budgets bounded.
- Use synthetic graph tests for constraints and real 20-doc regression for quality.
- Do not change final evaluation formula until the graph-building behavior improves.

## Implementation Order

Recommended order:

1. Phase 0 control run
2. Phase 1 objective simulator
3. Phase 3 specific-parent promotion
4. Phase 5 repair budget
5. Phase 4 constrained optimizer
6. Phase 2 cluster/family pools
7. Phase 7 persistence/evaluation audit
8. Phase 8 regression
9. Phase 6 LLM cluster planner only if non-LLM Stage C plateaus

Reason:

- objective simulator gives visibility first
- specific-parent promotion and repair budget are likely to improve v3 immediately
- optimizer then uses these primitives
- cluster planner is larger and should be integrated after the objective path is proven
- LLM cluster planning is expensive and should not be the first dependency
