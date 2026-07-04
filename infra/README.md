# Infrastructure

This folder contains local infrastructure configuration for the development and production-style Docker stacks.

## Current services

- PostgreSQL for relational data.
- Redis for queues and cache.
- Qdrant for vector search.
- MinIO for S3-compatible object storage.
- LiteLLM as the model gateway.
- Ollama for local model serving.
- MLflow for experiment tracking.

> Qdrant and MLflow are gated behind the Compose `future` profile: they do
> **not** start with `make dev-up`. Enable them with
> `docker-compose --profile future ... up` once a consumer ships.

## Adding a service

When adding infrastructure, update:

1. `docker-compose.yml`.
2. `docker-compose.dev.yml` if local ports or bind mounts are required.
3. `docker-compose.prod.yml` if restart or deployment behavior differs.
4. `.env-example` for new configuration.
5. `README.md` and relevant docs.
