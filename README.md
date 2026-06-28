# jobfitengine.com

`jobfitengine.com` is an AI-native job intelligence and application assistant. It aggregates job ads, deduplicates and versions them, matches roles against a user profile, and helps generate ATS-friendly application material.

This repository is in active build-out. The current implementation covers the backend ingestion, normalization, and deterministic deduplication foundation. Product features such as resume upload, profile extraction, RAG, LLM labeling, ranking, application assistance, authentication, and observability are planned and tracked in [`docs/future-plans.md`](docs/future-plans.md).

## Current implementation

Implemented today:

- FastAPI application with `GET /health`, `POST /api/v1/clusters/search`, and `GET /api/v1/clusters/{cluster_id}`.
- Celery worker and beat setup for scheduled ingestion dispatch, normalization, and deduplication.
- Portal-config driven ingestion package with JSON API, HTML, Playwright, RSS, filesystem, and S3/MinIO artifact-store support.
- API-layer ingestion persistence with PostgreSQL tables and Alembic migration `0001_ingestion_state`.
- Deterministic normalization package, API persistence service, Celery task, canonical job schema, and Alembic migration `0002_canonical_schema`.
- Deterministic deduplication primitives, cluster schema, SQLAlchemy matchers/service, Celery task, and Alembic migration `0003_dedup_schema`.
- Cluster search and detail API with additive filters (remote policy, employment type, skills include/exclude, portal, keyword, exclude-unknown fields).
- Next.js job search web UI with cluster feed, primary filter bar, advanced filters sheet, sort controls, pagination, portal icons, and cluster detail overlay (Next.js intercepting routes).
- Local Docker Compose stack for API, worker, scheduler, web, PostgreSQL, Redis, Qdrant, MinIO, LiteLLM, Ollama, and MLflow.
- Structured plain-text logging across services and packages via the shared `jobfitengine_shared.logging` facade (loguru-backed, per-component/per-domain log files, env-configured levels, secret redaction, and correlation IDs). See [`docs/components/observability/README.md`](docs/components/observability/README.md) and ADR [`0002-structured-plain-text-logging.md`](docs/decisions/0002-structured-plain-text-logging.md).
- Global fuzzy-match configuration via three env knobs (`FUZZY_TITLE_THRESHOLD`, `FUZZY_ENUM_MAX_DIST`, `FUZZY_MIN_LENGTH`) applied uniformly by the dedup title matcher and the normalization enum matcher.
- LLM completion gateway (`packages/llm_gateway`): `CompletionClient` Protocol, `LiteLLMCompletionClient` (HTTP → LiteLLM proxy → Ollama/vLLM), and `DeterministicFakeCompletionClient` for tests.
- Versioned prompt library (`packages/ai`): YAML templates with declared `input_vars`, `allowed_outputs`, and `refusal_output`; validated on load.
- LLM extractor strategy in normalization pipeline: renders a versioned prompt, resolves input vars from earlier-extracted fields, calls the completion gateway; falls through gracefully when the gateway is not configured.
- Per-prompt model selection: each prompt YAML may declare an optional `model`; the LLM extractor resolves prompt override → pipeline default → `DEFAULT_CHAT_MODEL` (default `ollama/qwen3:4b`, with `ollama/llama3.1` also registered in LiteLLM) (M12).
- Forward-only company resolution: `CompanyResolver` walks domain-exact (minus an ATS denylist) → `match_key`-exact (legal-suffix-aware name key) → guarded fuzzy (rapidfuzz ≥95, ambiguity never auto-merges); runs inline in `NormalizationService._upsert_company` and never merges existing rows (M13). See [`docs/components/deduplication/README.md`](docs/components/deduplication/README.md).
- ATS portal discovery & detection: an ATS registry (`ashby`/`lever`/`greenhouse`) maps a posting URL to `(system, slug)`; a pre-normalization stage registers an employer's ATS slug and marks the aggregator copy `skipped`, while discovery materializes one templated ATS board per registered company (M13). See [`docs/components/ingestion/README.md`](docs/components/ingestion/README.md).

Not implemented yet as product APIs/UI:

- Resume upload, profile extraction, matching, applications, and feedback endpoints.
- RAG indexing/retrieval, LLM labeling, ranking model training/scoring, and application-document generation.
- Authentication and user-owned data flows.
- vLLM service wiring, observability dashboards, and production hardening.

## Product roadmap

The target product workflow is:

1. Ingest job ads from configured sources.
2. Normalize, deduplicate, version, and index postings.
3. Let a user upload a resume and define job preferences.
4. Use RAG and LLM labeling to score a sample of jobs.
5. Train a lightweight ranking model from labeled examples.
6. Score active jobs and show the best matches.
7. Generate tailored resume content and cover letters from grounded evidence.
8. Track application progress.

See [`docs/future-plans.md`](docs/future-plans.md) for the planned areas and [`docs/implementation-steps.md`](docs/implementation-steps.md) for the roadmap sequence.

## Architecture overview

```mermaid
flowchart TD
    S[Job Sources] --> I[Ingestion Connectors]
    I --> Raw[(MinIO / S3 Raw Artifacts)]
    I --> PG[(PostgreSQL)]
    I --> N[Normalizer]
    N --> PG
    N --> D[Deduplication Engine]
    D --> PG

    R[Resume Upload - planned] --> RP[Resume Parser - planned]
    RP --> PE[Profile Extractor]
    PE -. planned .-> PG
    PE -. planned .-> VDB[(Qdrant - planned retrieval)]

    PG -. planned .-> LF[LLM Labeling Workflow]
    VDB -. planned .-> LF
    LF -. planned .-> LDS[(Labeled Dataset)]
    LDS -. planned .-> MT[Model Training]
    MT -. planned .-> MR[Model Registry]

    MR -. planned .-> BS[Batch Scoring]
    BS -. planned .-> PG

    WEB[Next.js Job Search UI] --> API[FastAPI Backend]
    API --> PG
    API -. planned .-> VDB
    API -. planned .-> AG[LangGraph Agents]
    AG -. planned .-> LLM[LiteLLM Gateway]
    LLM --> OLLAMA[Ollama]
    LLM -. planned .-> VLLM[vLLM]
```

## Repository layout

```text
jobfitengine/
  apps/
    api/                 FastAPI application and workers
    web/                 Next.js frontend
  packages/
    ai/                  Versioned prompt library; RAG, agents, evaluators planned
    llm_gateway/         Completion gateway (CompletionClient, LiteLLMCompletionClient, fake); embedding surface planned
    deduplication/       Deterministic cluster contracts and merge primitives
    ingestion/           Portal config + discovery + scraper drivers + raw artifact store
    matching/            Feature pipeline, training, scoring, inference
    documents/           Resume parsing and document generation
    normalization/       Deterministic + LLM extraction, canonicalization
    shared/              Shared schemas, fuzzy matching, logging utilities
  docs/                  Architecture and implementation documentation
  infra/                 Local infrastructure config
  scripts/               Local developer scripts
  tests/                 Cross-service and integration tests
```

A detailed skeleton is available in [`docs/project-skeleton.md`](docs/project-skeleton.md).

## Main tech stack

| Area | Current / intended stack |
|---|---|
| Frontend | Next.js, React, TypeScript. Tailwind/shadcn UI are intended but the current app is a placeholder. |
| Backend API | FastAPI, Pydantic, SQLAlchemy, Alembic |
| Primary database | PostgreSQL |
| Vector database | Qdrant is in Compose; product retrieval is planned. |
| Queue and cache | Redis, Celery |
| Object storage | MinIO locally, S3 or Azure Blob later |
| AI orchestration | LangChain, LangGraph are dependencies/roadmap items; feature flows are planned. |
| LLM gateway | `packages/llm_gateway` implements the completion surface (M11); LiteLLM Proxy routes to Ollama locally. Embedding surface planned. |
| Local model serving | Ollama; default chat model `ollama/qwen3:4b` (`DEFAULT_CHAT_MODEL`), per-prompt overridable. |
| Production-style model serving | vLLM is planned; no Compose service is wired today. |
| ML ranking | scikit-learn, LightGBM are planned for ranking. |
| Experiment tracking | MLflow is in Compose; ranking experiments are planned. |
| Dataset versioning | DVC is planned. |
| Observability | OpenTelemetry, Prometheus, Grafana are planned. |

## Environment files

Copy the example file before running the stack:

```bash
cp .env-example .env
```

The `.env` file controls credentials, connection URLs, model endpoints, storage credentials, crawler settings, normalization settings, and feature flags. Host port bindings are currently defined in the Compose overlay files.

Do not commit `.env` files.

## Docker environments

This repository contains one base Compose file and two environment overlays.

| File | Purpose |
|---|---|
| `docker-compose.yml` | Shared service definitions, volumes, and networks. |
| `docker-compose.dev.yml` | Development overrides with hot reload and local bind mounts. |
| `docker-compose.prod.yml` | Production-style overrides with persistent services and fewer bind mounts. |

### Development environment

Start the full development stack:

```bash
make dev-up
```

Stop it:

```bash
make dev-down
```

View logs:

```bash
make dev-logs
```

Open a shell in the API container:

```bash
make api-shell
```

Open a shell in the web container:

```bash
make web-shell
```

### Production-style local environment

Build and start the production-style stack locally:

```bash
make prod-up
```

Stop it:

```bash
make prod-down
```

This mode is intended for deployment rehearsal. It is not a complete hardened production setup.

## Running tests with Docker

Run backend unit tests inside the API container:

```bash
make test-api
```

Run the frontend unit tests (Vitest) inside the web container:

```bash
make test-web
```

The web app has a Vitest unit suite under `apps/web/tests/unit`; `make test-web` runs `npm test` (`vitest run`). Playwright end-to-end tests live under `apps/web/tests/e2e`.

Run all tests:

```bash
make test
```

Run integration tests after the development stack is up:

```bash
make test-integration
```

Recommended local flow:

```bash
make dev-up
make db-migrate
make test
```

## Continuous integration

GitHub Actions runs the same Docker-based quality gates on every push to
`master`/`main` and on pull requests. The workflow
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) builds the core
service images, starts `postgres`, `minio`, `api`, and `web`, then runs
`make lint`, `make test`, and `make test-integration`. It deliberately skips
the heavy `ollama`/`litellm`/`qdrant`/`mlflow` images, which no lint or test
target needs.

## Useful Make targets

```bash
make help              # List available commands
make dev-up            # Start development stack
make dev-down          # Stop development stack
make dev-logs          # Tail logs
make db-migrate        # Run Alembic migrations
make db-revision msg="add jobs"  # Create migration
make seed              # Seed local data
make test              # Run backend and frontend tests
make lint              # Run backend and frontend linting
make format            # Format code
make clean             # Remove local containers, volumes, and cache
```

### Developer demo flow

The documented end-to-end developer flow walks raw data through every
shipped component against the dev compose stack's PostgreSQL + MinIO
services. Each target runs inside the `api` container:

```bash
docker-compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --no-deps postgres minio api web litellm ollama

make db-migrate
make ingest-demo       # scrape enabled portals into Postgres + MinIO
make normalize-demo    # drain queued normalizer_jobs into canonical rows + enhancer_jobs
make enhance-demo      # drain queued enhancer_jobs (LLM gap-fill) into dedup_jobs
make dedup-demo        # drain pending dedup_jobs and assign clusters
```

Per-stage summaries land under `data/processed/<stage>/_summary.json`
on the host; the source of truth is Postgres + MinIO.

Use the explicit `docker compose ... up` command above when you only want
the containers required by the manual demo chain. `enhance-demo` makes a
single LLM gap-fill call, so it additionally needs `litellm` (and `ollama`
for the default local model); the other three targets need only
`postgres`, `minio`, `api`, and `web`. `make dev-up` starts the full
development stack, including `worker`, `scheduler`, `redis`, `qdrant`, and
`mlflow`, which are not required for these one-by-one demo targets.

Redis/Celery are only needed for background async processing. Each
synchronous demo passes the "skip Celery enqueue" flag and hands off to the
next stage through the persisted outbox chain
(`normalizer_jobs -> enhancer_jobs -> dedup_jobs`): `normalize-demo` leaves
queued `enhancer_jobs`, `enhance-demo` drains those and leaves pending
`dedup_jobs`, and `dedup-demo` drains those from Postgres directly.

For iterating on a portal config or scraper driver without Docker, the
host-Python filesystem demos remain available as
`make ingest-files-demo` and `make normalize-files-demo`. There is no
filesystem-only deduplication equivalent because dedup is a Postgres
feature.

## Documentation

Start here:

- [`docs/README.md`](docs/README.md)
- [`docs/system-architecture.md`](docs/system-architecture.md)
- [`docs/database-schema.md`](docs/database-schema.md)
- [`docs/service-apis.md`](docs/service-apis.md)
- [`docs/implementation-steps.md`](docs/implementation-steps.md)
- [`docs/operations.md`](docs/operations.md)
- [`docs/security-requirements.md`](docs/security-requirements.md)
- [`docs/documentation-structure.md`](docs/documentation-structure.md)

Component documentation lives under [`docs/components/`](docs/components/).

## AI implementation rules

This repository includes two agent guidance files:

- [`AGENTS.md`](AGENTS.md), general implementation guidance for AI coding agents.
- [`CLAUDE.md`](CLAUDE.md), Claude-specific instructions that embed the same operational rules.

All AI-assisted changes should follow these rules:

1. Make small, reviewable changes.
2. Add or update tests with behavior changes.
3. Keep generated code typed, linted, and documented.
4. Prefer explicit interfaces over implicit conventions.
5. Do not add external services without updating Compose, docs, and `.env-example`.
6. Never invent business logic when requirements are unclear. Document assumptions instead.
