# API application

The API application is the backend entry point for `jobfitengine.com`.

## Responsibilities

- Expose HTTP APIs for the web app.
- Manage users, resumes, jobs, rankings, applications, and generated documents.
- Coordinate background jobs through Celery.
- Call domain services in `packages`.
- Validate all request, response, and LLM output schemas.

## Architecture

```text
routers -> services -> repositories -> database
                  -> package clients -> Qdrant, Redis, LiteLLM, MinIO
```

Route handlers should stay thin. Business logic belongs in service classes. Persistence logic belongs in repositories.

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
