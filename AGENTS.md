# AGENTS.md

This file applies to the whole repository.

## Project Map

Taxonomy Builder is a multi-service taxonomy construction system:

- `api-service`: Java 21 / Spring Boot 3.4 REST API. Owns HTTP contracts, validation, persistence through JPA repositories, Flyway migrations, API-key security, OpenAPI metadata, and RabbitMQ publishing.
- `worker-service`: Python 3.11 worker. Consumes RabbitMQ pipeline stages, parses uploaded documents, runs NLP, extracts terms, builds taxonomy edges, evaluates quality, and writes directly to PostgreSQL with SQLAlchemy models that mirror the Flyway schema.
- `web-app`: Next.js 16 / React 19 frontend. Uses App Router, server actions, generated OpenAPI types, and a feature-sliced-ish structure: `app`, `entities`, `features`, `shared`, `widgets`.
- `qa`: k6 and Postman checks for API behavior and load/performance scenarios.
- `infra`: RabbitMQ topology and Grafana/InfluxDB provisioning for performance dashboards.
- `scripts`: operational/regression utilities for quality runs, k6 execution, and building the lexicon of noun senses.
- `docs`: technical notes and future implementation tasks. Treat untracked docs as user-authored unless the current task explicitly asks to edit them.

## Non-Negotiable Testing Rule

New or changed code must be covered by tests in the same change.

- If behavior changes in `api-service`, add or update JUnit/Mockito/Spring tests under `api-service/src/test/java`.
- If behavior changes in `worker-service`, add or update pytest tests under `worker-service/tests`.
- If behavior changes in `web-app`, add or update Node test-runner tests near the touched layer, usually as `*.test.ts` or `*.test.tsx` under `web-app/src`.
- If API contracts, database migrations, queue routing, or generated frontend types change, cover both sides that are affected. For example, a new backend endpoint usually needs controller/service tests and frontend API wrapper/action tests if the web app consumes it.
- Do not finish a code task by saying tests are needed later. If a test cannot be added or run, explicitly explain the blocker and the residual risk.
- Documentation-only changes do not require tests, but do not use "docs only" as an excuse when behavior or configuration semantics changed.

## Repository Commands

From repository root:

```bash
docker compose up --build -d
docker compose -f docker-compose.dev.yml up -d
docker compose -f docker-compose.perf.yml up -d
./scripts/run_quality_regression.sh
./scripts/run_k6_perf.sh
```

Use `docker-compose.dev.yml` when running only PostgreSQL and RabbitMQ in Docker while developing services locally. Use `docker-compose.perf.yml` only for the InfluxDB/Grafana k6 trend stack.

Do not commit local data, model weights, uploads, `.env` files, virtualenvs, build outputs, reports, `.next`, `.test-dist`, `target`, or caches.

## Cross-Service Contracts

The three application projects share contracts through PostgreSQL, RabbitMQ, and HTTP.

- Database schema source of truth is `api-service/src/main/resources/db/migration`. Add a new Flyway migration for schema changes; do not edit already-applied migrations unless the task is explicitly local/prototype-only.
- Keep JPA entities in `api-service/src/main/java/com/taxonomy/api/entity` and SQLAlchemy models in `worker-service/app/db.py` aligned with migrations.
- Queue topology source of truth is `infra/rabbitmq/definitions.json`. Stage names must remain aligned across:
  - `api-service/src/main/java/com/taxonomy/api/service/PipelineStages.java`
  - `worker-service/app/consumer.py`
  - `worker-service/app/config.py`
  - RabbitMQ bindings in `infra/rabbitmq/definitions.json`
- Pipeline message fields are currently accepted in camelCase and snake_case by the worker. Preserve backward compatibility unless there is a coordinated migration.
- The API key header is `X-API-Key`. Web server-side requests set it in `web-app/src/shared/api/backend-client.ts`.
- API DTO or controller changes that affect frontend types should be followed by regenerating `web-app/src/shared/api/generated/openapi.d.ts` from the backend OpenAPI schema.

## api-service

### Structure

- Controllers: `api-service/src/main/java/com/taxonomy/api/controller`
- Services/business logic: `api-service/src/main/java/com/taxonomy/api/service`
- DTOs: `api-service/src/main/java/com/taxonomy/api/dto/request` and `api-service/src/main/java/com/taxonomy/api/dto/response`
- Entities/enums: `api-service/src/main/java/com/taxonomy/api/entity`
- Repositories: `api-service/src/main/java/com/taxonomy/api/repository`
- Messaging: `api-service/src/main/java/com/taxonomy/api/messaging`
- Security/config/OpenAPI: `api-service/src/main/java/com/taxonomy/api/config`
- Migrations: `api-service/src/main/resources/db/migration`
- Tests mirror these packages under `api-service/src/test/java`.

### Implementation Rules

- Keep controllers thin. Validation, transaction boundaries, conflict checks, and mapping decisions belong in services unless already established otherwise.
- Services use constructor injection and `@Transactional(readOnly = true)` at class level, with write methods annotated `@Transactional`.
- Preserve explicit domain exceptions: use `ResourceNotFoundException` for missing entities and `ConflictException` for active-job or uniqueness conflicts where existing code does so.
- Keep request validation in DTO records and service-level normalization for pipeline params.
- For new fields persisted to PostgreSQL, update Flyway migration, entity, repository/service mapping, response DTOs, and tests together.
- Preserve OpenAPI annotations on controllers when adding endpoints.
- Do not bypass repositories with ad hoc SQL in application code unless a repository query is not practical and the reason is clear.
- H2 is used for test profile; avoid PostgreSQL-only assumptions in unit/slice tests unless covered elsewhere.

### Test Commands

```bash
cd api-service
./mvnw test
```

The Maven build has a JaCoCo line coverage gate of `0.90`. Add targeted tests first, then run the full Maven test suite when Java code changed.

## worker-service

### Structure

- Entrypoint and health server: `worker-service/app/main.py`, `worker-service/app/health.py`
- RabbitMQ consumer and retry/DLQ behavior: `worker-service/app/consumer.py`
- Configuration: `worker-service/app/config.py`
- SQLAlchemy models/session: `worker-service/app/db.py`
- Job status and event helpers: `worker-service/app/job_helper.py`
- Pipeline orchestration:
  - import/chunking: `worker-service/app/pipeline/ingestion.py`
  - NLP/language: `worker-service/app/pipeline/nlp.py`
  - term extraction orchestration: `worker-service/app/pipeline/term_extraction.py`
  - term cleaning/methods/scoring/occurrences/spaCy helpers: `worker-service/app/pipeline/term_extraction_*`
  - taxonomy build orchestration: `worker-service/app/pipeline/taxonomy_builder.py`
  - taxonomy build internals: `worker-service/app/pipeline/taxonomy_build`
  - noun senses and the choice between them: `worker-service/app/pipeline/lexicon.py`, `worker-service/app/pipeline/word_senses.py`, data in `worker-service/app/resources`
  - graph quality/text encoder/evaluation: `worker-service/app/pipeline/taxonomy_quality.py`, `worker-service/app/pipeline/embedding_client.py`, `worker-service/app/pipeline/evaluation.py`

### Implementation Rules

- Keep `taxonomy_builder.py` as orchestration. Put detailed build behavior in focused modules under `worker-service/app/pipeline/taxonomy_build`.
- Keep pipeline handlers idempotent where existing behavior expects it. For example, import deletes old chunks for a document before inserting new chunks, and term extraction replaces concepts/occurrences for a collection.
- Use `update_job_status`, `add_job_event`, and `update_taxonomy_status` for user-visible stage progress.
- Respect cancellation checks in long loops.
- Do not add new pipeline stages without updating API stage definitions, worker stage map/config, RabbitMQ definitions, tests, and docs.
- Keep SQLAlchemy models in `app/db.py` aligned with Flyway migrations. PostgreSQL JSONB columns are modeled as `JSONB`; do not silently change JSON shapes without API and test coverage.
- Configuration belongs in `app/config.py` and should default to safe local behavior. New expensive or experimental ML/LLM features must be disabled by default.
- Avoid network/model downloads in ordinary unit tests. Mock spaCy, sentence-transformers, database, RabbitMQ, and external LLM clients where practical.

### Test Commands

```bash
cd worker-service
python -m pytest tests -v
python -m pytest tests/test_term_extraction.py -v
python -m pytest tests/test_taxonomy_builder_orchestration.py -v
```

Use targeted pytest files during development, then run the full worker suite when Python pipeline behavior changed. If adding coverage-sensitive code, prefer:

```bash
cd worker-service
python -m pytest tests --cov=app --cov-report=term-missing
```

## web-app

### Structure

- App Router pages and route handlers: `web-app/src/app`
- Backend request wrapper and generated OpenAPI types: `web-app/src/shared/api`
- Environment parsing: `web-app/src/shared/config`
- Shared UI/lib/types: `web-app/src/shared`
- Domain API wrappers, types, and small domain UI: `web-app/src/entities`
- User actions, forms, validators, and use-case components: `web-app/src/features`
- Page-level compositions: `web-app/src/widgets`
- Test stubs and module mocking utilities: `web-app/test`

### Implementation Rules

- Use the `@/*` path alias for source imports.
- Keep backend calls server-side through `backendRequest` or `backendRawRequest`; do not expose `TAXONOMY_API_KEY` to client components.
- Keep `entities/*/api` wrappers small and typed. Prefer generated OpenAPI-derived types in `shared/api/openapi.ts` and domain types in `entities/*/types`.
- Validate forms with zod schemas in `features/*/validators` and test schema edge cases.
- Server actions should return explicit result objects, catch `ApiError` with `isApiError`, and revalidate affected paths.
- Client components should stay focused on interaction and rendering. Avoid moving backend secrets or direct API fetches into client components.
- Existing UI uses Tailwind, CSS variables from `globals.css`, and shared primitives in `shared/ui`. Extend the existing primitives before adding one-off styling patterns.
- Generated file `web-app/src/shared/api/generated/openapi.d.ts` should only be edited by `npm run generate:api-types`.

### Test And Quality Commands

```bash
cd web-app
npm test
npm run test:coverage:ci
npm run lint
npm run typecheck
npm run build
```

`npm run test:coverage:ci` enforces line coverage `90%` and branch coverage `80%` by default. Use targeted tests while iterating, but run the relevant full command set before finishing frontend code changes.

To regenerate API types after backend OpenAPI changes:

```bash
cd web-app
OPENAPI_SCHEMA_PATH=/tmp/taxonomy-api-docs.json npm run generate:api-types
```

## QA, Performance, And Regression

- k6 scripts live in `qa/k6` and share helpers from `qa/k6/common.js`.
- Postman collection/environment live in `qa/postman`.
- Keep only small sanitized files in `qa/test-data`; document expected behavior when adding samples.
- `./scripts/run_k6_perf.sh` requires the API and InfluxDB/Grafana perf stack. It writes summaries under `qa/k6-results/<run_label>/`.
- `./scripts/run_quality_regression.sh` requires a running API and input documents. Its built-in defaults reference local `data/uploads` paths that may not exist on another machine; pass explicit sanitized files when necessary.
- Performance or regression script changes need at least a dry-run-friendly path, shell syntax review, or focused test coverage for any extracted logic.

## Infra

- RabbitMQ definitions are loaded from `infra/rabbitmq/definitions.json` by `infra/rabbitmq/rabbitmq.conf`.
- When queue names, exchange names, DLQ behavior, or routing keys change, update both Docker definitions and application constants/stage maps.
- Grafana dashboards and provisioning under `infra/perf/grafana` are for k6 trends. Keep dashboards deterministic JSON and avoid embedding local-only URLs beyond documented defaults.
- Docker Compose service names and container names are referenced by scripts. If changing them, update scripts and README together.

## Scripts

- Use Bash with `set -euo pipefail` for shell scripts, matching existing scripts.
- Keep environment override names documented in each script's usage block.
- `worker-service/app/resources/lexicon.tsv.gz` is generated: change `scripts/lexicon_corrections.tsv`, `scripts/lexicon_class_names.tsv` or `scripts/lexicon_usual_senses.tsv` and run `scripts/build_lexicon.py`. Its sources go to `data/lexicon_sources` and stay local.
- Prefer small, testable Python functions when script logic grows beyond one-off orchestration.

## Documentation

- Keep README and docs aligned with actual commands, ports, env vars, and pipeline stages.
- `docs/qwen-llm-integration-tz.md` is a future technical task. Treat it as planning context, not implemented behavior.
- When adding new public API behavior, update README examples or docs if users need to know about it.

## Development Hygiene

- Assume the working tree may contain user changes. Do not revert or overwrite unrelated edits.
- Use `rg`/`rg --files` for searches.
- Keep changes scoped to the requested behavior and the tests needed for it.
- Avoid broad rewrites, formatting-only churn, and generated artifact churn unless required.
- Preserve ASCII in code and docs unless the file already uses non-ASCII or the content requires it.
- Secrets stay in local `.env` files only. Never commit real credentials, API keys, uploads, private documents, model weights, or local reports.
- Before finalizing a code change, report which test commands were run and any that were skipped.
