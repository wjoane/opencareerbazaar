# Tests

This folder contains cross-service and integration tests.

## Test categories

- Backend unit tests: `apps/api/tests`.
- Frontend tests: `apps/web`.
- Integration tests: `tests/integration`.
- Deployment scripts: `tests/deploy`, with a fake Docker. `make test-deploy` runs them on
  this machine and needs Linux with bash, git, flock, GNU df and Python.
- AI evaluation tests: add under `tests/evals` when prompt and RAG workflows are implemented.

## Docker usage

Start the development environment first:

```bash
make dev-up
```

Run all tests:

```bash
make test
```

Run integration tests:

```bash
make test-integration
```

Integration tests may use PostgreSQL, Redis, MinIO, and the API container. They should not call real external LLM providers by default.

## Opting in

Integration tests skip unless `INGESTION_INTEGRATION_TEST=1` / `NORMALIZATION_INTEGRATION_TEST=1` are set (`make test-integration` sets both)
*and* the required services are reachable. `make test-integration`
already sets that flag inside the API container, so the standard
workflow is:

```bash
make dev-up
make db-migrate     # applies all Alembic migrations (0001-0011)
make test-integration
```

Outside Docker, the same tests will skip cleanly — `pytest
tests/integration/` from the repo root is safe to run anywhere.
