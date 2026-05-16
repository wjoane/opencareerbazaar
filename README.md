# jobfitengine.com

`jobfitengine.com` is an AI-native job intelligence and application assistant. It aggregates job ads, deduplicates and versions them, matches roles against a user profile, and helps generate ATS-friendly application material.

The project is designed as a portfolio-grade AI engineering system. It includes job ingestion, semantic deduplication, resume parsing, RAG pipelines, LLM labeling, supervised ranking, application assistance, self-hosted model serving, evaluation, and observability.

## Product scope

The first release focuses on this workflow:

1. Ingest job ads from configured sources.
2. Normalize, deduplicate, version, and index postings.
3. Let a user upload a resume and define job preferences.
4. Use RAG and LLM labeling to score a sample of jobs.
5. Train a lightweight ranking model from labeled examples.
6. Score active jobs and show the best matches.
7. Generate tailored resume content and cover letters from grounded evidence.
8. Track application progress.

## Architecture overview

```mermaid
flowchart TD
    S[Job Sources] --> I[Ingestion Connectors]
    I --> Q[Redis Queue]
    Q --> N[Normalizer]
    N --> D[Deduplication Engine]
    D --> PG[(PostgreSQL)]
    D --> VDB[(Qdrant)]

    R[Resume Upload] --> RP[Resume Parser]
    RP --> PE[Profile Extractor]
    PE --> PG
    PE --> VDB

    PG --> LF[LLM Labeling Workflow]
    VDB --> LF
    LF --> LDS[(Labeled Dataset)]
    LDS --> MT[Model Training]
    MT --> MR[Model Registry]

    MR --> BS[Batch Scoring]
    BS --> PG

    WEB[Next.js Web App] --> API[FastAPI Backend]
    API --> PG
    API --> VDB
    API --> AG[LangGraph Agents]
    AG --> LLM[LiteLLM Gateway]
    LLM --> OLLAMA[Ollama]
    LLM --> VLLM[vLLM]
```

## Repository layout

```text
jobfitengine/
  apps/
    api/                 FastAPI application and workers
    web/                 Next.js frontend
  packages/
    ai/                  LLM gateway, RAG, agents, prompts, evaluators
    ingestion/           Portal config + discovery + scraper drivers + raw artifact store
    matching/            Feature pipeline, training, scoring, inference
    documents/           Resume parsing and document generation
    shared/              Shared schemas, constants, utilities
  docs/                  Architecture and implementation documentation
  infra/                 Local infrastructure config
  scripts/               Local developer scripts
  tests/                 Cross-service and integration tests
```

A detailed skeleton is available in [`docs/project-skeleton.md`](docs/project-skeleton.md).

## Main tech stack

| Area | Recommended stack |
|---|---|
| Frontend | Next.js, React, TypeScript, Tailwind CSS, shadcn/ui |
| Backend API | FastAPI, Pydantic, SQLAlchemy, Alembic |
| Primary database | PostgreSQL |
| Vector database | Qdrant |
| Queue and cache | Redis, Celery |
| Object storage | MinIO locally, S3 or Azure Blob later |
| AI orchestration | LangChain, LangGraph |
| LLM gateway | LiteLLM Proxy |
| Local model serving | Ollama |
| Production-style model serving | vLLM |
| ML ranking | scikit-learn, LightGBM |
| Experiment tracking | MLflow |
| Dataset versioning | DVC |
| Observability | OpenTelemetry, Prometheus, Grafana |

## Environment files

Copy the example file before running the stack:

```bash
cp .env-example .env
```

The `.env` file controls service ports, database credentials, model endpoints, storage credentials, and feature flags.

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

Run frontend tests inside the web container:

```bash
make test-web
```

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

## Documentation

Start here:

- [`docs/README.md`](docs/README.md)
- [`docs/system-architecture.md`](docs/system-architecture.md)
- [`docs/database-schema.md`](docs/database-schema.md)
- [`docs/service-apis.md`](docs/service-apis.md)
- [`docs/implementation-steps.md`](docs/implementation-steps.md)
- [`docs/operations.md`](docs/operations.md)
- [`docs/security-requirements.md`](docs/security-requirements.md)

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
