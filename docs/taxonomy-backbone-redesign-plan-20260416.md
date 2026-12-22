# Taxonomy Backbone-First Redesign Plan

## Goal

Replace the current `edge-first` taxonomy construction flow with a `backbone-first` architecture that builds a stable domain skeleton before selecting local parent-child edges.

Primary target:

- materially increase `largest_component_ratio`
- increase `coverage` without reopening obvious garbage edges
- reduce dependence on late-stage connectivity repair
- stop using semantic relatedness as a direct proxy for hypernymy

This document is the implementation plan I will follow.

## Progress Tracking

Status legend:

- `[ ]` not started
- `[/]` in progress
- `[x]` completed
- `[-]` skipped or intentionally deferred

Global checkpoints:

- [x] Phase 1 complete
- [x] Phase 2 complete
- [x] Phase 3 complete
- [x] Phase 4 complete
- [x] Phase 5 complete
- [x] Final regression run completed
- [x] Metrics compared against baseline reports
- [x] Follow-up redesign decisions documented

Evidence snapshot, 2026-04-16:

- Added new modules:
  - `worker-service/app/pipeline/taxonomy_build/concept_normalization.py`
  - `worker-service/app/pipeline/taxonomy_build/concept_families.py`
  - `worker-service/app/pipeline/taxonomy_build/backbone_types.py`
  - `worker-service/app/pipeline/taxonomy_build/backbone_induction.py`
  - `worker-service/app/pipeline/taxonomy_build/family_assignment.py`
  - `worker-service/app/pipeline/taxonomy_build/family_taxonomy.py`
  - `worker-service/app/pipeline/taxonomy_build/hypernym_features.py`
  - `worker-service/app/pipeline/taxonomy_build/hypernym_scorer.py`
  - `worker-service/app/pipeline/taxonomy_build/assembly_constraints.py`
  - `worker-service/app/pipeline/taxonomy_build/graph_assembly.py`
- Extended core integration points:
  - `worker-service/app/pipeline/taxonomy_build/build_context.py`
  - `worker-service/app/pipeline/taxonomy_build/build_types.py`
  - `worker-service/app/pipeline/taxonomy_build/build_generation.py`
  - `worker-service/app/pipeline/taxonomy_embedding.py`
  - `worker-service/app/pipeline/taxonomy_build/edge_selector.py`
  - `worker-service/app/pipeline/taxonomy_build/build_expansion.py`
  - `worker-service/app/pipeline/taxonomy_build/build_recovery_quality.py`
- Verification:
  - `python -m pytest worker-service/tests -v` -> `248 passed`
- Regression evidence:
  - baseline report: `reports/quality_runs/qwen-llm-corpus20-domain-head-recovery-20260416`
  - redesign report: `reports/quality_runs/qwen-llm-corpus20-backbone-redesign-20260416`
  - regression command:
    - `POLL_MAX_ATTEMPTS=1080 POLL_INTERVAL_SEC=2 ./scripts/run_quality_regression.sh --save-report --report-dir reports/quality_runs/qwen-llm-corpus20-backbone-redesign-20260416 data/uploads/corpus_llm_20_20260416/*.pdf`
  - result:
    - `SUCCESS progress=100`
    - `edge_count: 16 -> 23`
    - `coverage: 0.2299 -> 0.2989`
    - `largest_component_ratio: 0.1034 -> 0.1954`
    - `component_count: 71 -> 64`
    - `fragmentation_index: 0.8161 -> 0.7356`
    - `quality_score_10: 2.557 -> 2.295`

Regression comparison summary, 2026-04-16:

| metric | baseline | backbone redesign | delta |
| --- | ---: | ---: | ---: |
| `edge_count` | `16` | `23` | `+7` |
| `coverage` | `0.2299` | `0.2989` | `+0.0690` |
| `coverage_candidate_set` | `0.2118` | `0.2824` | `+0.0706` |
| `largest_component_ratio` | `0.1034` | `0.1954` | `+0.0920` |
| `component_count` | `71` | `64` | `-7` |
| `fragmentation_index` | `0.8161` | `0.7356` | `-0.0805` |
| `low_score_edge_ratio` | `0.0625` | `0.0870` | `+0.0245` |
| `quality_score_10` | `2.5570` | `2.2950` | `-0.2620` |

Interpretation:

- backbone-first redesign materially improved graph coverage and connectivity
- the redesign did not yet improve the composite quality score
- the remaining gap is likely coming from evaluation penalties outside pure connectivity, especially generic-label behavior and edge precision mix
- job-event evidence points at a concrete regression driver:
  - `generic_label_edges: 5 -> 11`
  - baseline event log: `reports/quality_runs/qwen-llm-corpus20-domain-head-recovery-20260416/taxonomy_job_events.json`
  - redesign event log: `reports/quality_runs/qwen-llm-corpus20-backbone-redesign-20260416/taxonomy_job_events.json`
- next tuning should focus on precision recovery inside the stronger backbone rather than on adding even more edges

## Why The Current Design Plateaus

Current build flow in practice:

1. extract concepts
2. generate pairwise candidates from Hearst, embedding clustering, lexical heuristics
3. filter/re-rank candidates
4. patch disconnected graph with repair passes
5. run global selector on a noisy candidate pool

Main systemic weaknesses:

- `embedding_clustering` creates semantically related edges, not true `is-a` edges
- graph connectivity is repaired after the fact instead of being designed in from the start
- concept normalization and family induction are too weak before edge generation
- selector optimizes over a flat noisy pool instead of over structured concept families

## Target Architecture

New build strategy:

1. **Concept normalization layer**
2. **Backbone induction**
3. **Family assignment**
4. **Intra-family taxonomy induction**
5. **Inter-family bridge selection**
6. **Global constrained graph assembly**
7. **Small post-processing only**

### High-Level Data Flow

```text
documents
  -> term extraction
  -> concept normalization
  -> concept families
  -> backbone roots
  -> family-local edge candidates
  -> inter-family edge candidates
  -> hypernym scorer
  -> constrained graph assembly
  -> persist taxonomy
```

### Core Principle

Do not ask the system to infer the entire taxonomy directly from local pairwise similarity.

Instead:

- identify stable domain anchors first
- attach concepts to anchors or families
- build local taxonomies inside those families
- only then assemble the final DAG

## Planned Architecture Changes

### 1. Concept Normalization Layer

Purpose:

- reduce duplicate concepts
- identify weak/generic anchors intentionally
- separate artifacts from true domain concepts

Planned outputs:

- normalized canonical labels
- alias groups
- head/modifier decomposition
- concept quality flags
- family hints

Files to update:

- `worker-service/app/pipeline/term_extraction.py`
- `worker-service/app/pipeline/term_extraction_cleaning.py`
- `worker-service/app/pipeline/term_extraction_constants.py`

New files:

- `worker-service/app/pipeline/taxonomy_build/concept_normalization.py`
- `worker-service/app/pipeline/taxonomy_build/concept_families.py`

Expected behavior:

- concepts like `palm model`, `preference model`, `reward model` become part of a shared family
- weak anchors like `model`, `data`, `prompt` are kept only when supported by families
- evaluation/document artifacts are pruned earlier

### 2. Backbone Induction

Purpose:

- create a small stable skeleton of domain roots before graph selection

Backbone node examples:

- `model`
- `data`
- `instruction`
- `preference`
- `reward`
- `prompt`
- `reasoning`
- `feedback`

Possible second-tier roots:

- `language model`
- `preference optimization`
- `reward modeling`
- `retrieval`
- `tool use`

New files:

- `worker-service/app/pipeline/taxonomy_build/backbone_induction.py`
- `worker-service/app/pipeline/taxonomy_build/backbone_types.py`

Files to update:

- `worker-service/app/pipeline/taxonomy_build/build_context.py`
- `worker-service/app/pipeline/taxonomy_build/build_types.py`
- `worker-service/app/pipeline/taxonomy_builder.py`

Expected behavior:

- build process always produces a small connected skeleton when enough domain support exists
- LCR is raised by design, not by emergency repair later

### 3. Family Assignment

Purpose:

- assign each concept to one or more candidate backbone families before edge generation

Signals:

- head token match
- lexical specialization
- document co-occurrence
- embedding-to-family prototype similarity
- LLM family classification only as optional support

New files:

- `worker-service/app/pipeline/taxonomy_build/family_assignment.py`

Files to update:

- `worker-service/app/pipeline/taxonomy_build/lexical_specialization.py`
- `worker-service/app/pipeline/taxonomy_embedding.py`

Expected behavior:

- `palm model` is routed into the `model` family before graph building
- `instruction data` is routed into the `data` and `instruction` neighborhood in a controlled way

### 4. Intra-Family Taxonomy Induction

Purpose:

- build local edges only inside coherent families
- stop allowing free-form global semantic jumps

Candidate sources to keep:

- lexical specialization
- controlled head-parent recovery
- Hearst relations
- asymmetric semantic cues

Candidate sources to demote:

- raw embedding clustering as direct final edge producer

Files to update heavily:

- `worker-service/app/pipeline/taxonomy_build/build_generation.py`
- `worker-service/app/pipeline/taxonomy_embedding.py`
- `worker-service/app/pipeline/taxonomy_text.py`
- `worker-service/app/pipeline/taxonomy_build/edge_filters.py`
- `worker-service/app/pipeline/taxonomy_build/edge_scoring.py`

New files:

- `worker-service/app/pipeline/taxonomy_build/family_taxonomy.py`
- `worker-service/app/pipeline/taxonomy_build/hypernym_features.py`

Expected behavior:

- semantic similarity is only one feature, not the main decision rule
- unrelated neighbors like `rlhf -> turing nlg` are blocked before selector stage

### 5. Hypernym Scorer

Purpose:

- replace "similarity means parenthood" with a dedicated `is-a` scoring layer

Scorer inputs:

- lexical containment
- head/modifier structure
- df asymmetry
- family membership
- co-occurrence asymmetry
- parent validity
- semantic asymmetry
- LLM judgment features

New files:

- `worker-service/app/pipeline/taxonomy_build/hypernym_scorer.py`

Files to update:

- `worker-service/app/pipeline/taxonomy_build/pair_ops.py`
- `worker-service/app/pipeline/taxonomy_build/edge_scoring.py`
- `worker-service/app/pipeline/taxonomy_build/llm_edge_judge.py`

Later optional extension:

- trainable ranker replacing handcrafted blend logic

### 6. Global Constrained Graph Assembly

Purpose:

- assemble final taxonomy from structured candidates under graph constraints

Constraints:

- DAG only
- one preferred parent for most nodes
- parent hubness caps
- generic anchor caps
- backbone connectivity objective
- family coverage objective

Files to update heavily:

- `worker-service/app/pipeline/taxonomy_build/edge_selector.py`

Possible new files:

- `worker-service/app/pipeline/taxonomy_build/graph_assembly.py`
- `worker-service/app/pipeline/taxonomy_build/assembly_constraints.py`

Expected behavior:

- selector becomes a graph assembler, not a late salvage mechanism
- repair passes become secondary, not core

### 7. Repair And Expansion Simplification

Purpose:

- keep only limited post-build repair for exceptional leftovers

Files to simplify after backbone-first rollout:

- `worker-service/app/pipeline/taxonomy_build/build_expansion.py`
- `worker-service/app/pipeline/taxonomy_build/build_recovery_quality.py`
- `worker-service/app/pipeline/taxonomy_build/connectivity_repair.py`
- `worker-service/app/pipeline/taxonomy_linking.py`

Target end state:

- fewer late-stage candidate explosions
- fewer low-trust connectivity bridges
- smaller reliance on `component_bridge`, `component_anchor_bridge`, `connectivity_repair_fallback`

## Rollout Plan

### Phase 1. Backbone Foundations

Goal:

- create normalization and backbone layers without replacing the whole graph builder yet

Implementation:

- add concept normalization module
- add family induction
- add backbone induction
- feed backbone metadata into existing build context
- keep current selector and repair as fallback

Files:

- add `taxonomy_build/concept_normalization.py`
- add `taxonomy_build/concept_families.py`
- add `taxonomy_build/backbone_induction.py`
- update `build_context.py`
- update `build_types.py`
- update `taxonomy_builder.py`

Success criteria:

- backbone roots are visible in job events and candidate logs
- concepts gain family assignments
- no regression in worker stability

Checkpoint list:

- [x] Add `concept_normalization.py`
- [x] Add `concept_families.py`
- [x] Add `backbone_induction.py`
- [x] Extend build context with normalization and backbone metadata
- [x] Emit backbone/family diagnostics in job events
- [x] Add Phase 1 tests
- [x] Run targeted Phase 1 pytest
- [x] Run full worker pytest after Phase 1
- [x] Mark `Phase 1 complete`

Metric checkpoint:

- [ ] Capture pre-Phase-1 baseline
- [ ] Capture post-Phase-1 regression metrics
- [ ] Confirm no regression in precision proxy metrics
- [ ] Confirm backbone roots appear in persisted diagnostics

Evidence:

- Added tests:
  - `worker-service/tests/test_concept_normalization.py`
  - `worker-service/tests/test_concept_families.py`
  - `worker-service/tests/test_backbone_induction.py`
  - `worker-service/tests/test_taxonomy_build_context.py`
- Build context now carries:
  - `concept_metadata`
  - `alias_groups`
  - `family_map`
  - `family_assignments`
  - `family_roots`
  - `backbone_roots`
  - `primary_family_by_concept`
  - `backbone_edges`

### Phase 2. Family-Local Candidate Generation

Goal:

- stop generating most edges globally

Implementation:

- rework `build_generation.py` so edge candidates are produced per family
- demote raw embedding clustering to support-only mode
- route lexical/Hearst/domain-head edges through family scope

Files:

- update `build_generation.py`
- update `taxonomy_embedding.py`
- update `lexical_specialization.py`
- add `family_taxonomy.py`
- add `family_assignment.py`

Success criteria:

- noisy cross-family semantic edges drop sharply
- accepted edge precision improves before repair

Checkpoint list:

- [x] Refactor `build_generation.py` to family-local candidate generation
- [x] Demote raw embedding clustering to support-only mode
- [x] Add `family_taxonomy.py`
- [x] Add `family_assignment.py`
- [x] Route lexical/domain-head/Hearst generation through family scope
- [x] Persist or log family-local candidate diagnostics
- [x] Add Phase 2 tests
- [x] Run targeted Phase 2 pytest
- [x] Run full worker pytest after Phase 2
- [x] Mark `Phase 2 complete`

Metric checkpoint:

- [ ] Compare cross-family bad-edge rate before vs after Phase 2
- [ ] Compare accepted edge precision proxy before vs after Phase 2
- [ ] Verify semantic-only garbage edges are reduced before repair

Evidence:

- `build_generation.py` now:
  - filters Hearst and embedding candidates through `filter_family_compatible_edges`
  - adds deterministic `build_backbone_candidate_edges`
- `taxonomy_embedding.py` now:
  - accepts `family_map`
  - accepts `primary_family_by_concept`
  - accepts `backbone_roots`
  - penalizes or skips family-incompatible parent selection
- Added tests:
  - `worker-service/tests/test_family_assignment.py`
  - `worker-service/tests/test_family_taxonomy.py`
  - `worker-service/tests/test_taxonomy_build_generation_extended.py`
  - `worker-service/tests/test_taxonomy_embedding_extended.py`

### Phase 3. Hypernym Scoring Layer

Goal:

- introduce explicit `is-a` scoring

Implementation:

- build hypernym features
- replace current blend-heavy edge score logic with feature-based scorer
- keep LLM as validator or weak label source, not primary decision-maker

Files:

- add `hypernym_features.py`
- add `hypernym_scorer.py`
- update `edge_scoring.py`
- update `pair_ops.py`
- update `llm_edge_judge.py`

Success criteria:

- semantic-only bad edges disappear from accepted graph
- lexical and family-consistent edges are favored more consistently

Checkpoint list:

- [x] Add `hypernym_features.py`
- [x] Add `hypernym_scorer.py`
- [x] Replace current blend-heavy scoring path with explicit hypernym scorer
- [x] Rewire `edge_scoring.py` and `pair_ops.py`
- [x] Reposition `llm_edge_judge.py` as support signal, not primary scorer
- [x] Add Phase 3 tests
- [x] Run targeted Phase 3 pytest
- [x] Run full worker pytest after Phase 3
- [x] Mark `Phase 3 complete`

Metric checkpoint:

- [ ] Compare semantic-only false positives before vs after Phase 3
- [ ] Compare accepted method mix before vs after Phase 3
- [ ] Verify family-consistent lexical edges are promoted more reliably

Evidence:

- Added files:
  - `worker-service/app/pipeline/taxonomy_build/hypernym_features.py`
  - `worker-service/app/pipeline/taxonomy_build/hypernym_scorer.py`
- Integrated into:
  - `build_generation.py`
  - `build_expansion.py`
  - `edge_scoring.py`
  - `pair_ops.py`
  - `llm_edge_judge.py`
- Added tests:
  - `worker-service/tests/test_hypernym_scorer.py`
  - `worker-service/tests/test_taxonomy_build_edge_scoring.py`
  - `worker-service/tests/test_pair_ops_extended.py`
  - `worker-service/tests/test_llm_edge_judge.py`

### Phase 4. Graph Assembly Rewrite

Goal:

- replace current selector-centric assembly with constrained final graph optimization

Implementation:

- rework selector into graph assembly layer
- explicitly optimize for backbone-connected coverage
- limit multiple weak parents

Files:

- update `edge_selector.py`
- optionally add `graph_assembly.py`
- optionally add `assembly_constraints.py`

Success criteria:

- `largest_component_ratio` rises materially without low-trust repair bursts
- fewer post-hoc rewrites and emergency bridges

Checkpoint list:

- [x] Rework `edge_selector.py` into constrained graph assembly
- [x] Add `graph_assembly.py` if needed
- [x] Add `assembly_constraints.py` if needed
- [x] Encode backbone connectivity objective explicitly
- [x] Encode generic-anchor and hubness constraints explicitly
- [x] Add Phase 4 tests
- [x] Run targeted Phase 4 pytest
- [x] Run full worker pytest after Phase 4
- [x] Mark `Phase 4 complete`

Metric checkpoint:

- [ ] Compare `largest_component_ratio` before vs after Phase 4
- [ ] Compare `low_trust_repair_edge_ratio` before vs after Phase 4
- [ ] Compare component count before vs after Phase 4

Evidence:

- Added files:
  - `worker-service/app/pipeline/taxonomy_build/assembly_constraints.py`
  - `worker-service/app/pipeline/taxonomy_build/graph_assembly.py`
- `edge_selector.py` now:
  - seeds backbone edges
  - applies `allow_cross_family_edge`
  - uses assembly utility with backbone/family bonuses
- Added tests:
  - `worker-service/tests/test_graph_assembly.py`
  - `worker-service/tests/test_edge_selector_extended.py`

### Phase 5. Repair Simplification

Goal:

- reduce the system to a cleaner steady-state design

Implementation:

- remove or heavily shrink late connectivity heuristics
- keep only small safety fallback passes

Files:

- update `build_expansion.py`
- update `build_recovery_quality.py`
- update `connectivity_repair.py`
- update `taxonomy_linking.py`

Success criteria:

- final graph quality depends mainly on backbone + scorer + assembly
- repair code is no longer the main reason the graph is connected

Checkpoint list:

- [x] Shrink `build_expansion.py` responsibilities
- [x] Shrink `build_recovery_quality.py` responsibilities
- [x] Shrink `connectivity_repair.py` responsibilities
- [x] Shrink `taxonomy_linking.py` repair path usage
- [x] Keep only limited fallback repair logic
- [x] Add Phase 5 tests
- [x] Run targeted Phase 5 pytest
- [x] Run full worker pytest after Phase 5
- [x] Mark `Phase 5 complete`

Metric checkpoint:

- [ ] Compare late-repair edge count before vs after Phase 5
- [ ] Confirm final graph remains connected enough without major repair bursts
- [ ] Confirm precision proxy does not regress after repair simplification

Evidence:

- `build_expansion.py` now:
  - applies `allow_cross_family_edge` to repair edges
  - uses hypernym scorer instead of raw blend path
  - reduces orphan/component/anchor budgets when backbone roots exist
- `build_recovery_quality.py` now:
  - caps connectivity repair budget when backbone roots exist
- Verification covered by:
  - `worker-service/tests/test_taxonomy_build_expansion.py`
  - `worker-service/tests/test_build_recovery_quality_extended.py`

## Testing Strategy

Every rollout phase must be covered by worker tests.

New test areas:

- family induction correctness
- backbone root induction
- family-local candidate generation
- semantic-only edge rejection
- graph assembly under constraints

Files to add:

- `worker-service/tests/test_concept_normalization.py`
- `worker-service/tests/test_concept_families.py`
- `worker-service/tests/test_backbone_induction.py`
- `worker-service/tests/test_family_assignment.py`
- `worker-service/tests/test_family_taxonomy.py`
- `worker-service/tests/test_hypernym_scorer.py`
- `worker-service/tests/test_graph_assembly.py`

Files to extend:

- `worker-service/tests/test_taxonomy_build_generation_extended.py`
- `worker-service/tests/test_taxonomy_build_edge_filters_extended.py`
- `worker-service/tests/test_taxonomy_build_edge_scoring.py`
- `worker-service/tests/test_edge_selector_extended.py`
- `worker-service/tests/test_taxonomy_builder_orchestration.py`
- `worker-service/tests/test_evaluation_extended.py`

## Metrics To Track During Redesign

Primary:

- `largest_component_ratio`
- `coverage`
- `coverage_candidate_set`
- `quality_score_10`
- `generic_label_edge_ratio`
- `low_trust_repair_edge_ratio`

Secondary:

- accepted edges by method
- family-local vs cross-family edges
- count of late repair edges
- count of backbone-supported nodes
- depth distribution

Regression checkpoints:

- [x] Save baseline report for comparison
- [ ] Save report after Phase 1
- [ ] Save report after Phase 2
- [ ] Save report after Phase 3
- [ ] Save report after Phase 4
- [x] Save report after Phase 5
- [x] Produce summary table of metric deltas

Regression status, 2026-04-16:

- Live regression completed successfully against the user's running local stack.
- Saved report:
  - `reports/quality_runs/qwen-llm-corpus20-backbone-redesign-20260416`
- Comparison baseline:
  - `reports/quality_runs/qwen-llm-corpus20-domain-head-recovery-20260416`

## Non-Goals

Not planned as the first major redesign step:

- full ML training pipeline for a learned edge ranker
- replacing all heuristic logic with LLM calls
- changing DB schema immediately
- changing API contracts

These can come later if the backbone-first design stabilizes.

## Implementation Order I Will Follow

1. add concept normalization and family induction
2. add backbone induction and wire it into build context
3. refactor candidate generation to family-local mode
4. introduce dedicated hypernym scoring
5. rewrite selector into constrained graph assembly
6. simplify late repair passes
7. rerun regression corpus and compare against current reports

Execution checkpoints:

- [x] Start Phase 1
- [x] Start Phase 2
- [x] Start Phase 3
- [x] Start Phase 4
- [x] Start Phase 5
- [x] Run final regression corpus
- [x] Write redesign outcome summary

## Expected Result

If this plan is implemented correctly, the taxonomy builder should stop behaving like a noisy relation miner with late graph patching and start behaving like a structured taxonomy inducer with an explicit domain skeleton.

## Stage 2: Phase B - Learned Hypernym Ranking

### Goal

Keep the stronger `backbone-first` graph structure, but replace the current heuristic-heavy parent scoring with a learned `is-a` ranker that is trained on external datasets first and only then supplemented by local silver labels.

Primary target:

- reduce `generic_label_edges`
- reduce semantic-but-not-taxonomic parent choices
- keep or improve `coverage` and `largest_component_ratio`
- recover and exceed the previous `quality_score_10`

Current status, 2026-04-16:

- implementation status: `Phase B engineered and runtime-integrated`
- data status: `WordNet + local report labels built and trained`
- regression status: `completed twice on the 20-doc corpus`
- acceptance status: `not yet met`

Phase B evidence snapshot:

- downloaded external corpus:
  - `data/datasets/hypernym/raw/manifest.json`
- unified training dataset:
  - `data/datasets/hypernym/training_rows.jsonl`
  - `data/datasets/hypernym/manifest.json`
  - summary: `582382` rows, `291191` positives, `291191` negatives
- trained model artifact:
  - `data/models/hypernym_ranker.joblib`
- offline metrics:
  - `AUC=0.6163`
  - `PR-AUC=0.6364`
  - `precision@1=0.6892`
  - `precision@3=0.6826`
  - `MRR=0.9688`
- live regression reports:
  - backbone-only: `reports/quality_runs/qwen-llm-corpus20-backbone-redesign-20260416`
  - phase-b v1: `reports/quality_runs/qwen-llm-corpus20-phase-b-hypernym-ranker-20260416`
  - phase-b v2: `reports/quality_runs/qwen-llm-corpus20-phase-b-hypernym-ranker-v2-20260416`

Phase B result summary:

- `v1` improved graph growth strongly:
  - `coverage_candidate_set: 0.2824 -> 0.3412`
  - `largest_component_ratio: 0.1954 -> 0.2529`
  - but `quality_score_10: 2.295 -> 2.183`
  - failure driver: `low_trust_repair_edge_ratio: 0.1304 -> 0.2667`
- `v2` fixed low-trust repair inflation:
  - `low_trust_repair_edge_ratio: 0.2667 -> 0.0`
  - `repair_without_llm_ratio: 1.0 -> 0.0`
  - but over-corrected connectivity:
  - `coverage_candidate_set: 0.3412 -> 0.2471`
  - `largest_component_ratio: 0.2529 -> 0.1609`
  - `quality_score_10: 2.183 -> 2.005`
- direct conclusion:
  - learned ranker infrastructure is in place
  - current model/calibration does not yet beat the backbone-only graph on final quality
  - next work should target calibrated repair/anchor policy rather than another architecture rewrite

Phase B.1 tuning update, 2026-04-17:

- implemented a shared low-trust repair policy in runtime code:
  - `worker-service/app/pipeline/taxonomy_build/assembly_constraints.py`
  - `worker-service/app/pipeline/taxonomy_build/build_expansion.py`
  - `worker-service/app/pipeline/taxonomy_build/edge_selector.py`
- policy change:
  - removed the blunt learned-ranker hard gate that caused `v2` to collapse coverage/LCR
  - replaced it with structural gating:
    - reject `component_anchor_bridge` edges that have no lexical/family/head signal
    - keep structurally supported repair edges such as same-head / parent-token-subset / family-compatible bridges
    - persist `ranker_score` into candidate logs and repair evidence so selector and diagnostics see the same signal
- evidence:
  - targeted tests:
    - `python -m pytest worker-service/tests/test_taxonomy_build_expansion.py worker-service/tests/test_edge_selector_extended.py worker-service/tests/test_taxonomy_build_generation_extended.py -v`
    - result: `34 passed`
  - full worker suite:
    - `python -m pytest worker-service/tests -v`
    - result: `263 passed`
- runtime status:
  - live regression for this tuning pass still requires a worker restart on the new Python code before fresh metrics can be trusted

Phase B.1 live regression update, 2026-04-17:

- corrected regression command support:
  - added `EXTRA_JOB_PARAMS_JSON` to `scripts/run_quality_regression.sh`
  - reason: the first 2026-04-17 run did not include hypernym-ranker params and therefore reported `ranker_enabled=false`
  - validation: `bash -n scripts/run_quality_regression.sh`
- invalid diagnostic run:
  - report: `reports/quality_runs/qwen-llm-corpus20-phase-b-hypernym-ranker-v3-20260417`
  - status: invalid for Phase B because `ranker_enabled=false`
  - result: `edge_count=20`, `coverage=0.2644`, `largest_component_ratio=0.1609`, `quality_score_10=2.218`
- corrected Phase B v3 run:
  - report: `reports/quality_runs/qwen-llm-corpus20-phase-b-hypernym-ranker-v3-enabled-20260417`
  - params included:
    - `enable_hypernym_ranker=true`
    - `hypernym_ranker_model_path=/Users/tslnkk/Desktop/projects/taxonomy/data/models/hypernym_ranker.joblib`
    - `hypernym_ranker_min_score=0.6`
    - `hypernym_ranker_top_k=4`
    - `hypernym_ranker_require_family_compatibility=true`
  - event evidence: `Adaptive edge accept thresholds ... ranker=true`
  - result: `edge_count=21`, `coverage=0.2644`, `coverage_candidate_set=0.2471`, `largest_component_ratio=0.1609`, `quality_score_10=2.005`
  - conclusion: same as v2; low-trust repair stayed clean, but connectivity was still over-pruned
- rejection diagnosis from candidate logs:
  - good bridge `palm -> palm model` was rejected as `family_incompatible_repair`
  - bad anchor bridges such as `source models -> augmented generation` were rejected as `low_trust_anchor_signal`
  - fix added after diagnosis:
    - `allow_cross_family_edge(..., features, ranker_score)` now allows strong lexical-containment repair bridges with high semantic/ranker support
    - integration updated in `build_expansion.py` and `edge_selector.py`
  - validation:
    - `python -m pytest worker-service/tests/test_graph_assembly.py worker-service/tests/test_taxonomy_build_expansion.py worker-service/tests/test_edge_selector_extended.py -v`
    - result: `28 passed`
    - `python -m pytest worker-service/tests -v`
    - result: `264 passed`
  - next runtime checkpoint:
    - restart worker and rerun `qwen-llm-corpus20-phase-b-hypernym-ranker-v4-enabled`

### Why Phase B Is The Right Next Step

Phase A already solved the main structural problem:

- graph coverage is higher
- largest component is materially larger
- component count is lower

But the regression run also showed the remaining bottleneck:

- `generic_label_edges: 5 -> 11`
- `low_score_edge_ratio: 0.0625 -> 0.0870`
- `quality_score_10: 2.557 -> 2.295`

So the next step should not be "more connectivity". It should be "better parent selection".

### Design Principle

Use the new backbone and family assignment as the search space constraint, and use a learned ranker only to decide:

- which parent among valid family-compatible candidates is best
- when a candidate should be rejected entirely
- when a generic backbone parent should lose to a more specific family parent

The learned model must not become a free-form graph generator. It should be a constrained scorer inside the current architecture.

### Data Strategy

Priority order:

1. public external datasets
2. domain-adapted synthetic labels from LLM or rules
3. local silver labels from current reports and candidate logs

Rationale:

- external datasets reduce overfitting to our current heuristic behavior
- local silver labels are still useful, but only as a supplement
- the final model should learn generic hypernymy first, then adapt to LLM-domain vocabulary

### Candidate External Datasets

Use only primary or official sources where possible.

1. Princeton WordNet
   - use as a large source of positive `hypernym/hyponym` lexical pairs
   - good for broad lexical supervision and hard negatives from siblings/co-hyponyms
   - source: <https://wordnet.princeton.edu/>
   - license: <https://wordnet.princeton.edu/license-and-commercial-use>

2. HyperLex
   - use as a graded lexical entailment benchmark and calibration set
   - useful for score calibration and model sanity checks, not just binary training
   - source paper: <https://aclanthology.org/J17-4004/>

3. SemEval-2018 Task 9: Hypernym Discovery
   - use as an external ranking benchmark for candidate hypernym retrieval
   - useful for measuring retrieval-style ranking quality, not only pair classification
   - source paper: <https://aclanthology.org/S18-1115/>

4. EVALution 1.0
   - use as a mixed relation dataset for training hard negatives
   - hypernymy positives plus synonymy/antonymy/meronymy negatives are useful for relation discrimination
   - source paper: <https://aclanthology.org/W15-4208/>
   - distribution note: public paper says dataset is freely downloadable, but current catalog appears at LDC:
     - <https://catalog.ldc.upenn.edu/LDC2020T06>

Dataset preference for actual implementation:

- `WordNet` for bulk positives and lexical negatives
- `EVALution` for relation-type hard negatives if download is practical
- `HyperLex` for score calibration and regression checks
- `SemEval-2018 Task 9` for ranking evaluation

Fallback if any dataset is inaccessible or license-blocked:

- continue with `WordNet + local silver + targeted LLM labels`

### New Files To Add

Training/data preparation:

- `scripts/build_hypernym_training_set.py`
- `scripts/download_hypernym_benchmarks.py`
- `scripts/train_hypernym_ranker.py`
- `scripts/evaluate_hypernym_ranker.py`

Worker-side model/runtime:

- `worker-service/app/pipeline/taxonomy_build/hypernym_training_data.py`
- `worker-service/app/pipeline/taxonomy_build/hypernym_label_sources.py`
- `worker-service/app/pipeline/taxonomy_build/hypernym_ranker.py`
- `worker-service/app/pipeline/taxonomy_build/hypernym_ranker_loader.py`
- `worker-service/app/pipeline/taxonomy_build/hypernym_ranker_features.py`

Tests:

- `worker-service/tests/test_hypernym_training_data.py`
- `worker-service/tests/test_hypernym_ranker.py`
- `worker-service/tests/test_hypernym_ranker_loader.py`
- `worker-service/tests/test_hypernym_ranker_integration.py`
- `worker-service/tests/test_hypernym_dataset_build_script.py`

Files To Extend

- `worker-service/app/pipeline/taxonomy_build/build_generation.py`
- `worker-service/app/pipeline/taxonomy_build/edge_selector.py`
- `worker-service/app/pipeline/taxonomy_build/build_expansion.py`
- `worker-service/app/pipeline/taxonomy_build/hypernym_features.py`
- `worker-service/app/config.py`
- `worker-service/tests/test_taxonomy_build_generation_extended.py`
- `worker-service/tests/test_edge_selector_extended.py`
- `worker-service/tests/test_taxonomy_build_expansion.py`

### Runtime Contract

The learned model should be optional and disabled by default.

New config flags:

- `ENABLE_HYPERNYM_RANKER=false`
- `HYPERNYM_RANKER_MODEL_PATH=data/models/hypernym_ranker.joblib`
- `HYPERNYM_RANKER_MIN_SCORE=0.60`
- `HYPERNYM_RANKER_TOP_K=8`
- `HYPERNYM_RANKER_REQUIRE_FAMILY_COMPATIBILITY=true`

Expected behavior:

- if the model file is absent, the pipeline falls back to current heuristic scorer
- if enabled, the learned score becomes the main parent-ranking signal
- current heuristic features remain available as model inputs and fallback diagnostics

### Phase B Implementation Outline

#### Phase B1. External Dataset Intake

Goal:

- build a reproducible supervised corpus from public sources before touching runtime scoring

What to implement:

- download adapters for approved external datasets
- normalization into a common schema:
  - `child`
  - `parent`
  - `label`
  - `source`
  - `split`
  - `relation_type`
  - `weight`
- hard-negative generation:
  - sibling negatives
  - reversed positives
  - related-but-not-hypernym negatives

Checkpoint list:

- [x] Confirm downloadability and license terms for chosen implemented dataset source
- [x] Add `scripts/download_hypernym_benchmarks.py`
- [x] Add `scripts/build_hypernym_training_set.py`
- [x] Normalize `WordNet` pairs into common schema
- [-] Normalize `HyperLex` into calibration/eval schema
- [-] Normalize `SemEval-2018 Task 9` into ranking-eval schema
- [-] Normalize `EVALution` if access is practical
- [x] Generate hard negatives
- [x] Save merged manifest under `data/datasets/hypernym/manifest.json`
- [x] Add script tests

Evidence to record later:

- chosen implemented dataset and license:
  - `WordNet`: `https://wordnet.princeton.edu/`
  - license: `https://wordnet.princeton.edu/license-and-commercial-use`
- row counts by source:
  - `WordNet`: `582330`
  - local reports: `52`
- positive/negative ratio:
  - `291191 / 291191`
- local adaptation inputs:
  - `reports/quality_runs/qwen-llm-corpus20-domain-head-recovery-20260416`
  - `reports/quality_runs/qwen-llm-corpus20-backbone-redesign-20260416`

#### Phase B2. Domain Adaptation Labels

Goal:

- bridge the gap between generic lexical hypernymy and LLM-domain terminology

What to implement:

- generate additional labels from:
  - accepted high-confidence family-local edges
  - rejected generic-label edges as negatives
  - targeted LLM adjudication on ambiguous LLM-domain pairs
- keep these labels lower-weight than curated external data

Checkpoint list:

- [x] Add `hypernym_label_sources.py`
- [x] Export local taxonomy candidate pairs into labelable format
- [x] Add rule-based positive and negative harvesters
- [x] Add optional LLM-label import path
- [x] Merge domain labels with external corpus using source weights
- [x] Add tests for label-source merging

Evidence to record later:

- count of sources used in current build:
  - external `WordNet`: `582330`
  - local report labels: `52`
  - imported LLM labels: `0` in the current run, but import path is implemented
- example accepted domain pairs from reports:
  - `model -> palm model`
  - `data -> instruction data`
- weight policy in current implementation:
  - `WordNet positives`: `1.0`
  - `WordNet hard negatives`: `0.9`
  - local report positives: `0.35`
  - reversed report negatives: `0.20`
  - optional imported LLM labels: `0.25` default

#### Phase B3. Model Training

Goal:

- train a compact binary or ranking model for `P(parent is hypernym of child)`

Recommended first model family:

- `LightGBM` or `XGBoost`-style tree ranker if dependency policy allows
- otherwise `scikit-learn HistGradientBoostingClassifier` or logistic regression baseline

Feature groups:

- lexical:
  - head match
  - suffix/prefix containment
  - token overlap
  - acronym compatibility
- structural:
  - family compatibility
  - same backbone flag
  - generic-parent flag
  - depth prior
- corpus statistics:
  - document frequency gap
  - asymmetric co-occurrence
  - parent support / child support
- embedding:
  - cosine similarity
  - directional distance features
  - local rank among family candidates
- heuristic legacy signals:
  - Hearst evidence count
  - lexical specialization score
  - domain-head recovery flag
  - current hypernym scorer output

Checkpoint list:

- [x] Add `hypernym_training_data.py`
- [x] Add `hypernym_ranker_features.py`
- [x] Add `scripts/train_hypernym_ranker.py`
- [x] Train baseline logistic or gradient-boosted model
- [x] Save local model artifact outside git
- [x] Log feature importances or coefficient summary
- [x] Add unit tests for feature extraction
- [x] Add training smoke test

Evidence to record later:

- chosen model type:
  - `calibrated logistic regression`
- train/validation split policy:
  - `row.split == train` for training
  - non-train rows for evaluation holdout
- coefficient summary is stored in:
  - `data/models/hypernym_ranker.joblib` metadata
- offline metrics:
  - `AUC=0.6163`
  - `PR-AUC=0.6364`
  - `precision@1=0.6892`
  - `precision@3=0.6826`
  - `MRR=0.9688`

#### Phase B4. Runtime Integration

Goal:

- make the learned ranker the primary scorer inside the current constrained builder

What to implement:

- model loading with explicit config gating
- use learned score in:
  - candidate ranking inside `build_generation.py`
  - parent selection in `edge_selector.py`
  - repair fallback ranking in `build_expansion.py`
- preserve backbone/family constraints as hard gates

Checkpoint list:

- [x] Add `hypernym_ranker.py`
- [x] Add `hypernym_ranker_loader.py`
- [x] Wire ranker into `build_generation.py`
- [x] Wire ranker into `edge_selector.py`
- [x] Wire ranker into `build_expansion.py`
- [x] Add config flags in `app/config.py`
- [x] Add runtime fallback to heuristic scorer
- [x] Add runtime integration tests

Evidence to record later:

- model enabled/disabled run comparison:
  - backbone-only report vs Phase B v1/v2 reports
- score distribution signal:
  - `avg_edge_score: 0.911 -> 0.904 -> 0.952`
- parent-choice examples changed:
  - v1 accepted more bridge edges through learned ranker path
  - v2 suppressed low-trust repair edges aggressively

#### Phase B5. Calibration And Thresholding

Goal:

- avoid replacing one heuristic problem with another threshold problem

What to implement:

- probability calibration on holdout data
- method-aware thresholds for:
  - generic parents
  - backbone roots
  - family-local specific parents
- optional top-1 vs top-k parent selection study

Checkpoint list:

- [x] Add `scripts/evaluate_hypernym_ranker.py`
- [x] Fit calibration on holdout set
- [ ] Compute precision-recall curves
- [x] Recompute runtime thresholds
- [ ] Compare top-1 and top-k behavior
- [x] Record threshold profile in docs

Evidence to record later:

- threshold/profile values used in Phase B live runs:
  - `enable_hypernym_ranker=true`
  - `hypernym_ranker_min_score=0.60`
  - `hypernym_ranker_top_k=4`
  - `hypernym_ranker_require_family_compatibility=true`
- calibration snapshot:
  - `Brier=0.2316`
- precision vs coverage tradeoff from live runs:
  - `v1`: better coverage/LCR, worse repair precision
  - `v2`: cleaner repair precision, worse coverage/LCR

#### Phase B6. Regression And Acceptance

Goal:

- prove that Phase B improves taxonomy quality on the real corpus, not only offline benchmarks

Acceptance targets:

- `generic_label_edges` lower than current redesign run
- `quality_score_10` at least back to baseline, preferably above it
- `coverage` not materially worse than current redesign run
- `largest_component_ratio` not materially worse than current redesign run

Checkpoint list:

- [x] Run 20-doc regression with heuristic scorer
- [x] Run 20-doc regression with learned ranker enabled
- [x] Compare `generic_label_edges`
- [x] Compare `quality_score_10`
- [x] Compare `coverage`
- [x] Compare `largest_component_ratio`
- [x] Compare `component_count`
- [x] Compare method mix and rejected-edge reasons
- [x] Write Phase B outcome summary

### Proposed Code Shape

Training set builder:

```python
from dataclasses import dataclass

@dataclass(frozen=True)
class HypernymTrainingRow:
    child: str
    parent: str
    label: int
    source: str
    relation_type: str
    split: str
    weight: float
```

Runtime scorer interface:

```python
class HypernymRanker:
    def score(self, child: str, parent: str, features: dict[str, float]) -> float:
        ...
```

Selector usage:

```python
if config.enable_hypernym_ranker and ranker is not None:
    edge_score = ranker.score(child, parent, feature_map)
else:
    edge_score = score_hypernym_candidate(candidate, context, feature_map)
```

Constraint rule:

```python
if not allow_cross_family_edge(parent, child, context):
    return reject("family_incompatible")
```

### Phase B Metrics

Offline:

- PR-AUC on pair classification
- precision@1, precision@3
- MRR on hypernym ranking tasks
- calibration error

Online taxonomy metrics:

- `quality_score_10`
- `generic_label_edges`
- `coverage`
- `coverage_candidate_set`
- `largest_component_ratio`
- `component_count`
- `low_score_edge_ratio`

### Phase B Risks

1. Generic lexical datasets may not cover LLM-domain concepts well enough.
   Mitigation:
   - use external data for base supervision and domain labels for adaptation.

2. Model may overfit to lexical containment and prefer trivial generic parents.
   Mitigation:
   - add explicit generic-parent penalties and hard negatives.

3. Ranking metrics may improve while full-taxonomy metrics stay flat.
   Mitigation:
   - accept model changes only through corpus regression, not offline benchmarks alone.

4. Dataset download or licensing may block part of the plan.
   Mitigation:
   - `WordNet + HyperLex + local silver` is enough for first implementation.

### Phase B Global Checkpoints

- [x] Dataset sources approved
- [x] External corpora downloaded
- [x] Unified training dataset built
- [x] Domain adaptation labels merged
- [x] First ranker trained
- [x] Runtime integration complete
- [x] Threshold calibration complete
- [x] 20-doc regression complete
- [ ] Metrics exceed current backbone-only run on precision-sensitive signals
- [x] Phase B documented with evidence
