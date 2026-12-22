# Taxonomy Quality Next Steps

Date: 2026-04-11

This document is a follow-up task note for a future coding agent. It is based on the first real Qwen-enabled run over 10 open-access arXiv NLP/Transformer PDFs.

The Qwen LLM integration works technically, but current taxonomy quality is still limited by noisy concepts and by connectivity-repair edges that optimize graph coverage more than taxonomic precision.

## 1. Reference Run

Corpus:

- `01_attention_is_all_you_need.pdf`
- `02_bert.pdf`
- `03_gpt3_language_models.pdf`
- `04_roberta.pdf`
- `05_t5.pdf`
- `06_sentence_bert.pdf`
- `07_electra.pdf`
- `08_xlnet.pdf`
- `09_bart.pdf`
- `10_reformer.pdf`

Final LLM-enabled run:

- collection: `c7e068a1-b13b-4511-876d-26d96082b9f1`
- job: `853a4003-e7bb-4a3a-8e00-67cbbc175ea0`
- taxonomy version: `c75d7ccc-f49c-4aee-9689-7bade56b1d55`
- status: `SUCCESS`
- taxonomy status: `READY`

Pipeline output:

- chunks: `2319`
- concepts: `76`
- final edges: `56`
- quality_score_10: `6.84`
- coverage: `0.8158`
- avg edge score: `0.6558`
- largest component ratio: `0.5658`
- component count: `21`
- low score edges: `27`
- orientation risk count: `5`

LLM participation:

- candidate rows: `129`
- candidates with `llm_score` in `feature_vector`: `40`
- candidates with `llm` evidence: `34`
- LLM decisions in evidence:
  - `reject / not_taxonomic`: `22`
  - `accept / is_a`: `12`
- final taxonomy edges with LLM evidence: `5`

Representative good LLM accepts:

```text
performance -> human performance
attention -> attention mechanisms
tasks -> generation tasks
attention -> decoder attention
training -> training dataset
```

Representative useful LLM rejects:

```text
bert -> outperforms bert
sentence -> sentence embed
model -> small models
tasks -> every task
language -> wmt english
decoder -> decoder attention
decoder attention -> attention mechanisms
masked language -> masked lm
glue -> glue leaderboard
text -> generated text
```

## 2. Current Quality Assessment

The current result is a useful automatic draft, not yet a reliable production taxonomy.

Approximate assessment:

- `6/10` as a smoke/regression proof and automatic draft.
- `4/10` as a final taxonomy without human review.

What works:

- End-to-end pipeline works with real PDFs.
- Qwen/Ollama is called by the worker and returns structured JSON.
- Qwen reduces risky orientation and rejects many non-taxonomic candidates.
- The graph is not empty and has reasonable coverage.

What does not work well:

- Concept extraction still admits generic/contextual labels.
- Connectivity repair adds edges that are graph bridges, not true taxonomy edges.
- Built-in quality score rewards coverage/connectivity more than taxonomic precision.
- LLM rejection is applied too locally; equivalent pair variants can still reach the final graph through another candidate path.

## 3. Concrete Bad Final Edges

The final graph still contains edges that should not be treated as `is_a` taxonomy relations:

```text
full attention -> correct answer
full attention -> every task
full attention -> conference paper
each model -> figure
each model -> sequence
each model -> data sets
model size -> maximum likelihood
model size -> billion parameters
set size -> how much
stream attention -> input
stream attention -> output
stream attention -> reinforcement learning
decoder model -> corrupted tokens
decoder model -> masking pattern
```

Many of these edges come from repair or bridge methods:

- `component_anchor_bridge`
- `connectivity_repair_fallback`
- `component_bridge`

These methods are useful for graph recovery, but their output must be lower-trust than direct Hearst/embedding/LLM-confirmed candidates.

## 4. Priority Improvements

### 4.1 Stronger Concept Filtering Before Build

Problem:

Bad concepts enter the graph before edge generation. Once they are concepts, repair logic tries to attach them somewhere.

Examples from the run:

```text
each model
every task
how much
only
figure
correct answer
conference paper
original word
corrupted tokens
masking pattern
outperforms bert
see appendix
```

Target behavior:

- These labels should either be filtered out during term extraction or marked as low-quality concepts that cannot become graph parents/children unless strongly supported.

Suggested implementation:

- Update `worker-service/app/pipeline/term_extraction_cleaning.py`.
- Extend noise/functional phrase detection with domain-agnostic generic phrase rules.
- Add an optional concept-quality reason field if useful for debugging.
- Consider adding a `concept_quality_flags` helper instead of only boolean filtering.

Candidate filters:

- Reject bare quantifier phrases:
  - `how much`
  - `each ...`
  - `every ...`
  - `only`
- Reject document artifact labels:
  - `figure`
  - `table`
  - `appendix`
  - `conference paper`
  - `see appendix`
- Reject evaluation/result fragments:
  - `correct answer`
  - `human performance` may be allowed, but `outperforms bert` should be rejected.
- Reject overly generic single common nouns unless they are domain anchors with high evidence:
  - `input`
  - `output`
  - `sequence`
  - `training`
  - `data`

Important nuance:

- Do not blindly reject all common ML terms. Some generic anchors are useful as roots, but they should have stricter parent/child rules and higher document/evidence thresholds.

Tests to add:

- `worker-service/tests/test_term_extraction_cleaning.py`
- `worker-service/tests/test_term_extraction_cleaning_extended.py`

Test cases:

```text
reject: each model
reject: every task
reject: how much
reject: see appendix
reject: outperforms bert
reject: correct answer
keep or low-trust: attention
keep or low-trust: model
keep: attention mechanisms
keep: decoder attention
keep: training dataset
```

### 4.2 Apply LLM Reject Globally By Pair Key

Problem:

LLM rejection is currently applied to a specific candidate instance. A similar or duplicate pair can still survive through another method or after candidate merging/selection.

Example pattern:

- Qwen rejects a risky candidate variant.
- Another variant with the same `(parent_label, child_label)` or near-equivalent direction remains accepted.
- Global selector can still choose the accepted variant.

Target behavior:

- A high-confidence LLM reject must suppress the normalized pair globally for the current taxonomy build.
- A high-confidence LLM reverse must suppress the original direction globally and prefer the reversed direction when both concepts exist.

Suggested implementation:

- In `worker-service/app/pipeline/taxonomy_build/llm_edge_judge.py`, expose a normalized LLM verdict map:

```python
dict[tuple[str, str], LlmApplication]
```

- Normalize keys with the same label normalization used by edge dedupe.
- Apply verdicts after candidate merge/dedup and before global selection.
- If any candidate for a pair has `reject` with confidence >= `llm_reject_confidence`, cap all candidate variants for that pair below selector floor.
- If any candidate has `accept` with confidence >= `llm_accept_confidence`, propagate `llm_score` and evidence to the surviving merged candidate.
- If multiple LLM judgments conflict, prefer:
  1. highest confidence
  2. `reject` over `accept` when confidence differs by less than `0.05`
  3. `reverse` over both only when both labels exist in concept map

Likely files:

- `worker-service/app/pipeline/taxonomy_build/llm_edge_judge.py`
- `worker-service/app/pipeline/taxonomy_build/build_generation.py`
- `worker-service/app/pipeline/taxonomy_build/edge_selector.py`

Tests to add:

- `worker-service/tests/test_llm_edge_judge.py`
- `worker-service/tests/test_taxonomy_build_generation_extended.py`

Test cases:

- One method produces accepted `model -> small models`, another LLM-judged variant rejects it; final candidate must be rejected.
- LLM accepts `attention -> attention mechanisms`; merged candidate keeps LLM evidence.
- LLM reverses `decoder attention -> attention`; final pair becomes `attention -> decoder attention` if both labels exist.

### 4.3 Gate Repair Edges With LLM Or Higher Evidence

Problem:

Connectivity repair is currently allowed to add weak semantic bridges to improve graph structure. This improves coverage but often harms taxonomic precision.

Bad examples:

```text
each model -> sequence
stream attention -> input
full attention -> right context
attention mechanisms -> human performance
```

Target behavior:

- Repair edges should be provisional by default.
- A repair edge should reach final taxonomy only if it has:
  - strong score/evidence, or
  - LLM accept, or
  - strong lexical/head relation, or
  - direct retrieval evidence if evidence linking is enabled.

Suggested implementation:

- Add config flags:

```env
REPAIR_EDGE_LLM_GATE_ENABLED=true
REPAIR_EDGE_REQUIRE_LLM_ACCEPT=false
REPAIR_EDGE_MIN_SCORE_WITHOUT_LLM=0.68
REPAIR_EDGE_MIN_SEMANTIC_WITHOUT_LLM=0.72
REPAIR_EDGE_LOW_TRUST_METHODS=component_anchor_bridge,connectivity_repair_fallback,component_bridge
```

- In edge selection, treat low-trust repair methods differently:
  - if `llm_decision_reject == 1`, reject hard.
  - if no LLM evidence and score below stricter threshold, reject or keep only in candidate logs.
  - if selected only for connectivity, mark evidence with `low_trust_repair=true`.

Likely files:

- `worker-service/app/config.py`
- `worker-service/app/pipeline/taxonomy_build_settings.py`
- `worker-service/app/pipeline/taxonomy_build/edge_selector.py`
- `worker-service/app/pipeline/taxonomy_build/build_expansion.py`
- `worker-service/app/pipeline/taxonomy_build/build_recovery_quality.py`

Tests to add:

- `worker-service/tests/test_edge_selector_extended.py`
- `worker-service/tests/test_taxonomy_build_expansion.py`
- `worker-service/tests/test_build_recovery_quality_extended.py`

Test cases:

- Weak `connectivity_repair_fallback` edge without LLM is not selected.
- Same edge with LLM accept can be selected.
- Same edge with LLM reject is never selected.
- Coverage can decrease without failing the build if precision gate improves.

### 4.4 Add Precision-Oriented Quality Metrics

Problem:

Current `quality_score_10` can overrate a graph because it values coverage, edge density, and connectivity. The LLM run had lower score than the non-LLM run even though orientation risk improved and many bad edges were rejected.

Target behavior:

- Quality score should distinguish:
  - structural coverage
  - taxonomy precision proxy
  - repair-edge risk
  - LLM/manual disagreement

Suggested new metrics:

```json
{
  "precision_proxy": {
    "llm_reject_selected_count": 0,
    "llm_accept_selected_count": 5,
    "low_trust_repair_edge_count": 20,
    "generic_label_edge_count": 8,
    "generic_label_edge_ratio": 0.14,
    "repair_without_llm_ratio": 0.45
  }
}
```

Score changes:

- Penalize final edges with:
  - low-trust repair method and no LLM accept
  - generic parent or child label
  - child document frequency much greater than parent document frequency
  - LLM reject selected into final graph
- Reward:
  - final edges with LLM accept
  - final edges supported by Hearst patterns plus retrieval evidence
  - lower orientation risk

Likely files:

- `worker-service/app/pipeline/evaluation.py`
- `worker-service/app/pipeline/taxonomy_quality.py`
- `api-service` response DTOs only if API contract needs explicit fields; current JSON metrics may already pass through.

Tests to add:

- `worker-service/tests/test_evaluation_extended.py`
- `worker-service/tests/test_taxonomy_quality.py`

### 4.5 Harden LLM Prompt For Taxonomy Precision

Problem:

Qwen is useful, but some accepts are still debatable:

```text
training -> training dataset
attention -> decoder attention
performance -> human performance
```

These are arguably useful in this corpus, but the prompt should be stricter about part-of, attribute, evaluation artifact, and contextual phrase relations.

Target behavior:

- The LLM should reject:
  - part-of/component relations unless explicitly allowed.
  - attribute/value relations.
  - benchmark/evaluation artifacts.
  - paper structure artifacts.
  - contextual phrases that are not stable concepts.

Suggested prompt additions in `worker-service/app/pipeline/taxonomy_build/llm_edge_judge.py`:

```text
Reject if the child is:
- a paper artifact: figure, table, appendix, section, conference paper
- an evaluation artifact: score, result, answer, leaderboard, benchmark split
- a contextual phrase: each model, every task, how much, only
- an attribute/value of the parent rather than a subtype
- a component/part of the parent rather than a subtype

Accept only if the child names a stable subtype, class, method, task type, model type, dataset type, or linguistic/ML concept under the parent.
```

Also consider adding a schema field:

```json
{
  "rejection_category": "not_subtype|part_of|attribute|paper_artifact|evaluation_artifact|generic_label|unknown"
}
```

If adding this field:

- Update `parse_llm_edge_judgment`.
- Store it in `evidence["llm"]`.
- Add tests for backward-compatible parsing when the field is absent.

Likely files:

- `worker-service/app/pipeline/llm_client.py`
- `worker-service/app/pipeline/taxonomy_build/llm_edge_judge.py`
- `worker-service/tests/test_llm_client.py`
- `worker-service/tests/test_llm_edge_judge.py`

## 5. Suggested Implementation Order

1. Add concept quality flags and tests for generic/contextual labels.
2. Add global LLM verdict propagation by normalized pair key.
3. Gate low-trust repair edges with stricter thresholds and LLM evidence.
4. Add precision-oriented evaluation metrics.
5. Harden LLM prompt and optionally add `rejection_category`.
6. Re-run the same 10-PDF corpus and compare against:
   - `c75d7ccc-f49c-4aee-9689-7bade56b1d55`
   - previous non-LLM run `ead62a20-8ea5-40b2-b432-5b28c9c21bad`

## 6. Acceptance Criteria

Use the same 10-PDF arXiv corpus for regression.

Minimum expected improvements:

- final edges with obvious paper artifacts: near zero
- final edges with `llm reject`: zero
- `orientation_risk_count`: not worse than `5`
- `generic_label_edge_ratio`: below `0.08`
- `repair_without_llm_ratio`: below `0.25`, or explicitly reported as a risk
- coverage may decrease, but should stay above `0.70`
- quality metrics should make it clear when precision improves even if coverage drops

Manual spot-check should not show edges like:

```text
full attention -> correct answer
full attention -> every task
each model -> figure
model size -> maximum likelihood
set size -> how much
stream attention -> input
```

## 7. Operational Notes From The Run

Local storage path mismatch can invalidate tests:

- API launched from `api-service` writes uploads to `api-service/data/uploads`.
- Worker launched from `worker-service` with default `STORAGE_PATH=./data/uploads` reads from `worker-service/data/uploads`.
- Docker worker reads `/data/uploads`.

Before running local real-corpus tests, make sure API and worker share the same physical upload directory.

Recommended local fix:

```bash
export STORAGE_PATH=/Users/tslnkk/Desktop/projects/taxonomy/data/uploads
```

Use that for both API and worker local processes, or run both through Docker with the shared `uploads` volume.

LLM env must be present in the actual worker process:

```env
LLM_EDGE_JUDGE_ENABLED=true
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=qwen3:4b-no-think
```

If `taxonomy_edge_candidates.feature_vector` has no `llm_score`, the worker did not run with LLM enabled or did not reach LLM candidate selection.
