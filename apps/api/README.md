# API application

Status: Partially implemented.

The API application is the backend entry point for `jobfitengine.com`. Today it exposes `GET /health` and runs background ingestion and normalization workers. Product routes for users, resumes, job browsing, rankings, applications, and generated documents are planned.

## Responsibilities

- Expose HTTP APIs for the web app.
- Coordinate ingestion and normalization background jobs through Celery.
- Persist ingestion state, canonical job records, and deduplication clusters.
- Call domain services in `packages`.
- Validate request and response schemas.

## Architecture

```text
routers -> services -> repositories -> database
                  -> package clients -> Qdrant, Redis, LiteLLM, MinIO
```

Only the health router is registered today. Route handlers should stay thin as product APIs are added. Business logic belongs in service classes.

## Recommended stack

- FastAPI
- Pydantic and pydantic-settings
- SQLAlchemy 2
- Alembic
- Celery
- Redis
- Qdrant client
- boto3 or MinIO client
- LangChain and LangGraph through `packages/ai`

## Local commands

Run from the repository root:

```bash
make dev-up
make test-api
make db-migrate
```

## Testing

- Unit tests live in `apps/api/tests`.
- Cross-service tests live in `tests/integration`.
- Tests must not call real LLMs by default.
- Use fake LLM clients and fixed fixtures for deterministic tests.
