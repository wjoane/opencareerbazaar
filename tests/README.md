# Tests

This folder contains cross-service and integration tests.

## Test categories

- Backend unit tests: `apps/api/tests`.
- Frontend tests: `apps/web`.
- Integration tests: `tests/integration`.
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

Integration tests may use PostgreSQL, Redis, Qdrant, MinIO, and the API container. They should not call real external LLM providers by default.
