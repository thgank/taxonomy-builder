# TZ: Qwen LLM Integration For Taxonomy Builder

Date: 2026-04-11

This document is a technical task for a future coding agent. The goal is to add local Qwen-based LLM support to the existing taxonomy builder without replacing the current deterministic/ML pipeline.

## 1. Current State

The project has three main services:

- `api-service`: Java/Spring REST API, PostgreSQL persistence, RabbitMQ publishing.
- `worker-service`: Python worker that parses documents, extracts terms, builds taxonomy edges, evaluates quality.
- `web-app`: Next.js UI.

The taxonomy build logic lives mostly in `worker-service/app/pipeline`.

Current pipeline:

1. Document import and chunking.
2. NLP and language detection.
3. Term extraction via TF-IDF, TextRank, spaCy noun phrases:
   - `worker-service/app/pipeline/term_extraction.py`
   - `worker-service/app/pipeline/term_extraction_methods.py`
4. Candidate edge generation:
   - Hearst patterns in `worker-service/app/pipeline/taxonomy_text.py`
   - embedding clustering in `worker-service/app/pipeline/taxonomy_embedding.py`
   - orchestration in `worker-service/app/pipeline/taxonomy_build/build_generation.py`
5. Candidate filtering/scoring:
   - `worker-service/app/pipeline/taxonomy_build/build_generation.py`
   - `worker-service/app/pipeline/taxonomy_build/edge_scoring.py`
   - optional `edge_ranker` loaded from `data/models/edge_ranker.joblib`
6. Connectivity repair and post-processing:
   - `worker-service/app/pipeline/taxonomy_build/build_expansion.py`
   - `worker-service/app/pipeline/taxonomy_build/build_recovery_quality.py`
7. Global edge selection:
   - `worker-service/app/pipeline/taxonomy_build/edge_selector.py`
8. Candidate logs and active-learning tables already exist:
   - `api-service/src/main/resources/db/migration/V4__quality_data_loop.sql`
   - `taxonomy_edge_candidates`
   - `taxonomy_edge_labels`
   - `taxonomy_threshold_profiles`
9. Edge ranker training script already exists:
   - `scripts/train_edge_ranker.py`

Important current limitation:

- `taxonomy_embedding.py` hardcodes `SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")`.
- There is no LLM service/client abstraction.
- There is no Qwen model cache volume in Docker.
- There is no explicit `llm_score` or `llm_decision` feature in candidate logs.

## 2. Target Outcome

Add optional Qwen support in two layers:

1. Qwen embedding model as a stronger multilingual embedding backend.
2. Qwen LLM judge/reranker for uncertain taxonomy edge candidates.

The LLM must not generate the whole taxonomy graph from scratch. It should judge or rerank candidate edges produced by the existing pipeline.

Primary integration point:

- After candidate generation and before final global edge selection.
- Specifically around `build_initial_state(...)` in `worker-service/app/pipeline/taxonomy_build/build_generation.py`.

The intended runtime behavior:

1. Existing Hearst + embedding methods generate candidate edges.
2. Existing scoring computes lexical, semantic, cooccurrence, parent-validity, ranker and evidence features.
3. LLM is called only for risky/uncertain candidates.
4. LLM response is stored in candidate evidence and feature vector.
5. Final score blends existing ML score and LLM score.
6. Global selector still makes the final graph decision and preserves structural constraints.

## 3. Recommended Models

Use official Hugging Face repositories when possible.

### 3.1 Embeddings

Recommended first choice:

- `Qwen/Qwen3-Embedding-0.6B`
- URL: https://huggingface.co/Qwen/Qwen3-Embedding-0.6B
- Official files URL: https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/tree/main
- License: Apache-2.0 per Hugging Face model card.
- Size: about 1.2 GB for official weights.
- Use for local development and low-memory machines.

Recommended stronger choice:

- `Qwen/Qwen3-Embedding-4B`
- URL: https://huggingface.co/Qwen/Qwen3-Embedding-4B
- Official files URL: https://huggingface.co/Qwen/Qwen3-Embedding-4B/tree/main
- License: Apache-2.0 per Hugging Face model card.
- Size: about 8.1 GB for official weights.
- Use when RAM/VRAM is available.

Fallback non-Qwen baseline:

- `BAAI/bge-m3`
- URL: https://huggingface.co/BAAI/bge-m3
- License: MIT per Hugging Face model card.
- Use if Qwen embeddings are too slow or hard to integrate.

### 3.2 LLM Judge

Recommended first local LLM judge:

- `Qwen/Qwen3.5-4B`
- URL: https://huggingface.co/Qwen/Qwen3.5-4B
- Official files URL: https://huggingface.co/Qwen/Qwen3.5-4B/tree/main
- License: Apache-2.0 per Hugging Face model card.
- Official weights size: about 9.3 GB.
- Quantized GGUF size: usually about 2.5-5 GB depending on quantization.
- Target use: local JSON edge judge for top-risk candidates.

Recommended stronger local LLM judge:

- `Qwen/Qwen3.5-9B`
- URL: https://huggingface.co/Qwen/Qwen3.5-9B
- Official files URL: https://huggingface.co/Qwen/Qwen3.5-9B/tree/main
- License: Apache-2.0 per Hugging Face model card.
- Official weights size: about 19.3 GB.
- Quantized GGUF size: usually about 5-10 GB depending on quantization.
- Target use: higher-quality edge judging if 4B is not good enough for Russian/Kazakh/domain language.

Do not use the maximum advertised context length by default. For edge judging, cap context to 4096 or 8192 tokens. Long context wastes memory because serving engines reserve KV cache.

## 4. Hardware Guidance

For a Mac with 150 GB free disk:

- Disk is enough for the recommended starting set:
  - `Qwen3-Embedding-0.6B`: about 1.2 GB.
  - `Qwen3.5-4B` quantized: about 2.5-5 GB.
  - Total practical cache footprint: about 5-10 GB.
- Avoid downloading duplicated copies into multiple caches:
  - Hugging Face: `~/.cache/huggingface`
  - Ollama: `~/.ollama/models`
  - LM Studio: its own model directory

Memory guidance:

- 2 CPU / 4 GB RAM is not enough for the full project plus local Qwen.
- 4 CPU / 16 GB RAM is a realistic minimum for the current ML pipeline without LLM.
- 8 CPU / 32 GB RAM is a realistic CPU-only starting point for Qwen3.5-4B quantized as an edge judge.
- Apple Silicon with 16 GB unified memory can test Qwen3.5-4B quantized with short prompts.
- Apple Silicon with 32 GB unified memory is much better for Qwen3.5-4B and Qwen3-Embedding-4B.
- NVIDIA 8 GB VRAM can run Qwen3.5-4B quantized with short context.
- NVIDIA 16 GB VRAM can run Qwen3.5-9B quantized more comfortably.
- NVIDIA 24 GB VRAM is a good minimum for QLoRA experiments on 9B.

## 5. Download And Local Serving Options

The first implementation should support an OpenAI-compatible local endpoint. This keeps `worker-service` independent from a specific serving engine.

Supported serving options:

1. Ollama
   - Best for quick local development.
   - Simple model management.
   - Usually exposes an OpenAI-compatible API at `/v1/chat/completions`.
2. llama.cpp server
   - Good for GGUF models and CPU/Metal.
   - Good fit for Mac.
3. vLLM
   - Better for NVIDIA GPU and production-style throughput.
   - Use OpenAI-compatible server.
4. LM Studio
   - Good manual local testing.
   - Not ideal for automated infra.

### 5.1 Recommended Local Dev Path

Use a local OpenAI-compatible endpoint:

- Base URL: `http://localhost:8000/v1`
- Chat endpoint: `http://localhost:8000/v1/chat/completions`
- Model name env var: `LLM_MODEL`

For future agents: do not hardcode Ollama, vLLM, or llama.cpp into pipeline logic. Implement only an HTTP client abstraction.

### 5.2 Model Cache Policy

Do not commit model weights to the repository.

Recommended local paths:

- Hugging Face cache: default `~/.cache/huggingface`
- Project-local optional cache: `./data/models/qwen`
- Docker model volume: `qwen-model-cache`

If using Docker, mount a persistent model cache:

```yaml
volumes:
  qwen-model-cache:
```

## 6. Configuration To Add

Add new config values to `worker-service/app/config.py`.

Proposed env vars:

```env
# Embedding backend
EMBEDDING_BACKEND=sentence_transformers
EMBEDDING_MODEL_NAME=Qwen/Qwen3-Embedding-0.6B
EMBEDDING_BATCH_SIZE=32
EMBEDDING_NORMALIZE=true

# LLM edge judge
LLM_EDGE_JUDGE_ENABLED=false
LLM_BASE_URL=http://localhost:8000/v1
LLM_API_KEY=local-dev-key
LLM_MODEL=Qwen3.5-4B
LLM_TIMEOUT_SECONDS=45
LLM_MAX_TOKENS=256
LLM_TEMPERATURE=0.0
LLM_TOP_P=1.0
LLM_MAX_CANDIDATES_PER_JOB=80
LLM_MIN_RISK_SCORE=0.45
LLM_NEAR_THRESHOLD_MARGIN=0.08
LLM_PROMPT_EVIDENCE_TOP_K=4
LLM_SCORE_BLEND_ALPHA=0.25
LLM_ACCEPT_CONFIDENCE=0.70
LLM_REVERSE_CONFIDENCE=0.80
LLM_REJECT_CONFIDENCE=0.75
```

Notes:

- Keep `LLM_EDGE_JUDGE_ENABLED=false` by default.
- `LLM_API_KEY` can be any dummy value for local servers that do not require auth.
- Use `LLM_TEMPERATURE=0.0` for deterministic JSON outputs.
- Use short output max tokens because response must be strict JSON.

## 7. Code Changes

### 7.1 Embedding Backend Abstraction

Create:

- `worker-service/app/pipeline/embedding_client.py`

Responsibilities:

- Load the configured embedding model once per worker process.
- Support existing default model and Qwen model via SentenceTransformers.
- Expose:

```python
def encode_texts(texts: list[str], *, normalize: bool = True) -> np.ndarray:
    ...
```

Refactor:

- `worker-service/app/pipeline/taxonomy_embedding.py`
- `worker-service/app/pipeline/taxonomy_build/connectivity_semantic.py`
- `worker-service/app/pipeline/taxonomy_linking.py`

Replace direct `SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")` calls with the shared embedding client.

Acceptance criteria:

- Existing tests pass with default model config.
- Qwen embedding model can be selected via `EMBEDDING_MODEL_NAME`.
- Model is cached per process and not reloaded inside loops.

### 7.2 LLM Client

Create:

- `worker-service/app/pipeline/llm_client.py`

Responsibilities:

- Minimal OpenAI-compatible HTTP client.
- No dependency on OpenAI SDK is required; use `httpx` or `requests`.
- Add `httpx>=0.27.0` to `worker-service/requirements.txt`.
- Enforce timeout.
- Return parsed JSON.
- Retry only once on transient network errors.
- Never fail the whole build if LLM is unavailable; log a warning and skip LLM scoring.

Suggested API:

```python
@dataclass(frozen=True)
class LlmEdgeJudgment:
    decision: str
    confidence: float
    relation: str
    correct_parent: str | None
    correct_child: str | None
    reason: str
    raw: dict

def judge_edge(payload: dict) -> LlmEdgeJudgment | None:
    ...
```

Allowed decisions:

- `accept`
- `reject`
- `reverse`
- `unsure`

Allowed relations:

- `is_a`
- `part_of`
- `related`
- `not_taxonomic`
- `unknown`

### 7.3 LLM Edge Judge Module

Create:

- `worker-service/app/pipeline/taxonomy_build/llm_edge_judge.py`

Responsibilities:

- Decide which candidate edges should be sent to LLM.
- Build prompt from candidate labels, features, and evidence snippets.
- Parse and validate LLM response.
- Convert response into an `llm_score`.
- Apply optional orientation reversal when confidence is high.

Candidate selection logic:

Call LLM only if at least one condition is true:

- `risk_score >= LLM_MIN_RISK_SCORE`
- `abs(final_score - min_score) <= LLM_NEAR_THRESHOLD_MARGIN`
- `rejection_reason in {"score_below_threshold", "low_semantic_evidence", "single_to_single"}`
- edge method is one of:
  - `embedding_clustering`
  - `embedding_clustering_relaxed`
  - `component_bridge`
  - `orphan_safe_link`
  - `connectivity_repair_fallback`
- orientation risk is detected:
  - child doc frequency is higher than parent doc frequency by at least 2
  - child token length is less than or equal to parent token length

Limit:

- Max LLM calls per job: `LLM_MAX_CANDIDATES_PER_JOB`.
- Sort candidates by risk descending, then closeness to threshold.

### 7.4 Prompt Contract

Use a strict system prompt:

```text
You are a taxonomy edge validator. Judge whether parent -> child is a valid taxonomic relation.
Return only valid JSON. Do not include markdown.
```

User prompt template:

```text
Language: {lang}

Candidate edge:
Parent: {parent}
Child: {child}

Question:
Is "Parent -> Child" a correct taxonomy edge?

Taxonomy relation means:
- child is a subtype, instance class, or narrower concept of parent
- parent is more general than child

Reject:
- merely related concepts
- part-of relations unless explicitly configured as allowed
- reversed direction
- noisy/generic labels

Signals:
base_score={base_score}
semantic_similarity={semantic_similarity}
lexical_similarity={lexical_similarity}
cooccurrence_support={cooccurrence_support}
parent_doc_freq={parent_doc_freq}
child_doc_freq={child_doc_freq}
method={method}

Evidence snippets:
{numbered_snippets}

Return JSON with this schema:
{
  "decision": "accept|reject|reverse|unsure",
  "confidence": 0.0,
  "relation": "is_a|part_of|related|not_taxonomic|unknown",
  "correct_parent": null,
  "correct_child": null,
  "reason": "short reason"
}
```

Validation rules:

- If JSON parsing fails, mark as skipped.
- Clamp confidence to `[0.0, 1.0]`.
- Unknown decision becomes `unsure`.
- Reject long `reason` values over 500 chars.
- Do not trust `correct_parent` or `correct_child` unless they match existing concept labels.

### 7.5 Score Mapping

Suggested conversion:

```python
def llm_score_from_judgment(judgment):
    if judgment.decision == "accept" and judgment.relation == "is_a":
        return 0.55 + (0.45 * judgment.confidence)
    if judgment.decision == "reverse":
        return 0.20
    if judgment.decision == "reject":
        return 0.10 + (0.20 * (1.0 - judgment.confidence))
    return 0.50
```

Blend:

- Add `llm_score` to `blend_scores(...)` or add a new score blending helper.
- Keep `LLM_SCORE_BLEND_ALPHA` low at first, for example `0.20-0.25`.
- Do not let LLM fully override high-quality Hearst evidence unless LLM confidence is very high.

Suggested final score:

```python
score = existing_final_score
if llm_score is not None:
    alpha = config.llm_score_blend_alpha
    score = ((1.0 - alpha) * score) + (alpha * llm_score)
```

Special cases:

- If decision is `reverse` and confidence >= `LLM_REVERSE_CONFIDENCE`, create a reversed candidate if it does not create immediate duplicate/cycle.
- If decision is `reject` and confidence >= `LLM_REJECT_CONFIDENCE`, cap score at `min(score, 0.45)`.
- If decision is `accept` and confidence >= `LLM_ACCEPT_CONFIDENCE`, floor score at `max(score, 0.62)`.

### 7.6 Build Pipeline Integration

Modify:

- `worker-service/app/pipeline/taxonomy_build/build_generation.py`

Integration site:

- Around the loop in `build_initial_state(...)` where `features`, `evidence_score`, `ranker_score`, `final_score`, and `reason` are computed.

Required changes:

- Compute LLM judgment after initial composite/evidence/ranker score is available.
- Attach LLM fields into `edge["evidence"]`.
- Add LLM fields into `features`.
- Pass `llm_score` into candidate logs.

Suggested evidence fields:

```json
{
  "llm": {
    "model": "Qwen3.5-4B",
    "decision": "accept",
    "confidence": 0.82,
    "relation": "is_a",
    "reason": "child is a narrower type of parent",
    "score": 0.919
  }
}
```

Suggested feature vector fields:

```json
{
  "llm_score": 0.919,
  "llm_confidence": 0.82,
  "llm_decision_accept": 1.0,
  "llm_decision_reject": 0.0,
  "llm_decision_reverse": 0.0,
  "llm_relation_is_a": 1.0
}
```

Update `scripts/train_edge_ranker.py` default feature list to optionally include:

- `llm_score`
- `llm_confidence`
- `llm_decision_accept`
- `llm_decision_reject`
- `llm_decision_reverse`
- `llm_relation_is_a`

### 7.7 Candidate Labels From LLM

Do not automatically write LLM labels into `taxonomy_edge_labels` in the first implementation.

First implementation should store LLM output only in:

- `taxonomy_edge_candidates.evidence`
- `taxonomy_edge_candidates.feature_vector`

Second implementation can add pseudo-label writing:

- `label_source = "llm"`
- label:
  - `accepted` for high-confidence `accept/is_a`
  - `rejected` for high-confidence `reject/not_taxonomic`
- `meta` stores raw LLM JSON.

If pseudo-labels are used in training, update `scripts/train_edge_ranker.py` so `label_source = "llm"` has lower training weight than manual labels.

Suggested weights:

- manual labels: `1.0`
- LLM labels: `0.45`
- weak heuristic labels: `0.30-0.45`

## 8. Database Changes

No mandatory DB migration is required for first implementation because candidate evidence and feature vector are JSONB.

Optional future migration:

Add explicit nullable columns to `taxonomy_edge_candidates`:

- `llm_score DOUBLE PRECISION`
- `llm_model VARCHAR(128)`
- `llm_decision VARCHAR(16)`
- `llm_confidence DOUBLE PRECISION`

Do this only if UI/API filtering by LLM fields becomes important.

## 9. API Changes

No mandatory API changes for first implementation.

Optional future API changes:

- Expose LLM evidence in candidate review endpoints.
- Add filter by `method=llm` or `llm_decision`.
- Add a setting in job params:

```json
{
  "llm_edge_judge_enabled": true,
  "llm_max_candidates_per_job": 80,
  "llm_score_blend_alpha": 0.25
}
```

## 10. Docker And Infra Changes

### 10.1 Minimal Dev Setup

Do not add LLM serving to the default `docker-compose.yml` first.

Use local server outside compose:

```env
LLM_EDGE_JUDGE_ENABLED=true
LLM_BASE_URL=http://host.docker.internal:8000/v1
LLM_API_KEY=local-dev-key
LLM_MODEL=Qwen3.5-4B
```

For local non-Docker worker:

```env
LLM_BASE_URL=http://localhost:8000/v1
```

### 10.2 Optional Compose Profile: Ollama

Add a separate file:

- `docker-compose.llm.yml`

Suggested service:

```yaml
version: "3.9"

services:
  ollama:
    image: ollama/ollama:latest
    container_name: taxonomy-ollama
    ports:
      - "11434:11434"
    volumes:
      - qwen-model-cache:/root/.ollama
    networks:
      - taxonomy-net

volumes:
  qwen-model-cache:

networks:
  taxonomy-net:
    external: false
```

Notes:

- Ollama's native API is on port `11434`.
- If OpenAI-compatible endpoint is needed, verify current Ollama API support in the local version before relying on it.
- If not available, use a thin compatibility proxy or use llama.cpp/vLLM.

### 10.3 Optional Compose Profile: vLLM

Use only for NVIDIA GPU machines.

Example service:

```yaml
services:
  vllm:
    image: vllm/vllm-openai:latest
    container_name: taxonomy-vllm
    ports:
      - "8000:8000"
    volumes:
      - qwen-hf-cache:/root/.cache/huggingface
    environment:
      HUGGING_FACE_HUB_TOKEN: ${HUGGING_FACE_HUB_TOKEN:-}
    command:
      - --model
      - Qwen/Qwen3.5-4B
      - --served-model-name
      - Qwen3.5-4B
      - --max-model-len
      - "8192"
      - --gpu-memory-utilization
      - "0.80"
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: 1
              capabilities: [gpu]
```

Keep this separate from the default compose because many dev machines do not have NVIDIA.

### 10.4 Docker Worker Environment

Add optional env vars to `worker-service` in `docker-compose.yml` only after the code exists:

```yaml
environment:
  LLM_EDGE_JUDGE_ENABLED: ${LLM_EDGE_JUDGE_ENABLED:-false}
  LLM_BASE_URL: ${LLM_BASE_URL:-http://host.docker.internal:8000/v1}
  LLM_API_KEY: ${LLM_API_KEY:-local-dev-key}
  LLM_MODEL: ${LLM_MODEL:-Qwen3.5-4B}
  EMBEDDING_MODEL_NAME: ${EMBEDDING_MODEL_NAME:-paraphrase-multilingual-MiniLM-L12-v2}
```

## 11. Requirements Changes

Update `worker-service/requirements.txt`:

```txt
httpx>=0.27.0
```

Optional, only if needed:

```txt
accelerate>=0.33.0
```

Do not add heavyweight serving dependencies like vLLM to `worker-service/requirements.txt`. Serving should be a separate process/container.

## 12. Tests To Add

Add focused unit tests. Do not require real Qwen downloads in CI.

### 12.1 LLM Client Tests

Create:

- `worker-service/tests/test_llm_client.py`

Test:

- Parses valid JSON.
- Handles invalid JSON as `None` or skipped judgment.
- Clamps confidence.
- Handles timeout/network exception without raising into build pipeline.

Use monkeypatch/fake HTTP client. Do not call real network.

### 12.2 LLM Edge Judge Tests

Create:

- `worker-service/tests/test_llm_edge_judge.py`

Test:

- Candidate selection only picks high-risk/near-threshold edges.
- Max candidates per job is respected.
- `accept` increases/blends score.
- `reject` caps score.
- `reverse` creates reversed edge only when concept labels match and confidence is high.
- Bad LLM output leaves edge unchanged.

### 12.3 Build Integration Tests

Extend:

- `worker-service/tests/test_taxonomy_build_generation_extended.py`
- or create `worker-service/tests/test_taxonomy_build_llm_integration.py`

Test:

- With `llm_edge_judge_enabled=false`, behavior is unchanged.
- With fake LLM enabled, candidate evidence includes `llm`.
- Candidate log `feature_vector` includes `llm_score`.
- Persisted candidate log still serializes JSON.

### 12.4 Regression

Run:

```bash
cd worker-service
pytest
```

If broader project validation is needed:

```bash
./scripts/run_quality_regression.sh
```

## 13. Implementation Phases

### Phase 1: Embedding Config

Tasks:

- Add embedding config.
- Create `embedding_client.py`.
- Replace hardcoded SentenceTransformer model names.
- Keep default model unchanged to avoid behavior changes.
- Add tests/mocks for model selection.

Acceptance:

- Default build works exactly as before.
- `EMBEDDING_MODEL_NAME=Qwen/Qwen3-Embedding-0.6B` is accepted.

### Phase 2: LLM Client Skeleton

Tasks:

- Add config vars.
- Add `llm_client.py`.
- Add JSON validation.
- Add no-op behavior when disabled.
- Add unit tests with fake HTTP responses.

Acceptance:

- No network call when `LLM_EDGE_JUDGE_ENABLED=false`.
- Network errors do not fail taxonomy build.

### Phase 3: LLM Judge Integration

Tasks:

- Add `taxonomy_build/llm_edge_judge.py`.
- Integrate into `build_initial_state`.
- Store LLM evidence and features.
- Add blend logic.
- Add tests with fake LLM responses.

Acceptance:

- LLM is called only for selected candidates.
- Max calls per job is respected.
- Existing global selector remains the final arbiter.

### Phase 4: Infra

Tasks:

- Add optional compose file for LLM serving.
- Add worker env vars to compose.
- Document local startup commands.

Acceptance:

- A developer can run worker against `http://localhost:8000/v1`.
- Default compose still works without LLM.

### Phase 5: Distillation Into Edge Ranker

Tasks:

- Add optional LLM feature names to `scripts/train_edge_ranker.py`.
- Optionally ingest high-confidence LLM pseudo-labels with reduced sample weight.

Acceptance:

- Edge ranker can train with LLM-enriched features.
- Manual labels remain higher priority than LLM labels.

## 14. Local Manual Test Scenario

1. Start infrastructure:

```bash
docker compose -f docker-compose.dev.yml up -d
```

2. Start API locally:

```bash
cd api-service
./mvnw spring-boot:run
```

3. Start LLM server separately on port `8000` with OpenAI-compatible API.

4. Start worker locally:

```bash
cd worker-service
LLM_EDGE_JUDGE_ENABLED=true \
LLM_BASE_URL=http://localhost:8000/v1 \
LLM_API_KEY=local-dev-key \
LLM_MODEL=Qwen3.5-4B \
LLM_MAX_CANDIDATES_PER_JOB=20 \
python -m app.main
```

5. Run a full pipeline job with params:

```json
{
  "method_term_extraction": "both",
  "method_taxonomy": "hybrid",
  "max_terms": 200,
  "min_freq": 2,
  "similarity_threshold": 0.55,
  "llm_edge_judge_enabled": true,
  "llm_max_candidates_per_job": 20
}
```

6. Verify:

- job completes;
- candidate logs persisted;
- some candidate `evidence` rows contain `llm`;
- final taxonomy still has no cycles;
- quality metrics do not regress sharply.

## 15. Quality And Safety Constraints

LLM output must be treated as probabilistic evidence, not as truth.

Rules:

- Do not let LLM bypass cycle removal.
- Do not let LLM bypass low-quality label filters.
- Do not let LLM generate new concepts in first implementation.
- Do not call LLM for every pair by default.
- Do not fail the whole job because the LLM server is down.
- Store raw LLM evidence for auditability.
- Keep manual labels higher priority than LLM pseudo-labels.

## 16. Open Questions

Future agent should decide these after first implementation:

- Whether `part_of` should be allowed as taxonomy edge or rejected.
- Whether Kazakh/Russian prompts should be localized or kept in English.
- Whether the UI needs explicit LLM evidence display.
- Whether to persist `llm_score` as a DB column or keep it in JSONB.
- Whether Qwen3.5-4B is good enough or Qwen3.5-9B is needed.

## 17. Definition Of Done

The integration is done when:

- Default behavior remains unchanged with LLM disabled.
- Qwen embedding model can be selected via env var.
- LLM edge judge can run against a local OpenAI-compatible endpoint.
- LLM is called only for bounded high-risk/uncertain candidates.
- Candidate evidence includes LLM judgment.
- Candidate feature vector includes LLM features.
- Tests cover disabled mode, fake accept/reject/reverse outputs, invalid JSON, and network failure.
- Worker tests pass.
- README or this document contains local startup instructions.
