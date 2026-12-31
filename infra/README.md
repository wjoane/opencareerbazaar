# Infrastructure

This folder contains local infrastructure configuration for the development and production-style Docker stacks.

## Current services

- PostgreSQL for relational data.
- Redis for queues and cache.
- Qdrant for vector search.
- MinIO for S3-compatible object storage.
- LiteLLM as the model gateway. `litellm/log_redaction.py` masks every configured
  `*_API_KEY` and `*_MASTER_KEY` value in its log, because Gemini keys travel in the
  request URL and LiteLLM's own masking misses the newer key format.
- Ollama for local model serving.
- MLflow for experiment tracking (M29). Tracking store: a dedicated Postgres
  database created by `postgres/init/02-mlflow.sh`; artifacts: the MinIO models
  bucket. The image is built locally from `mlflow/Dockerfile` because the stock
  `ghcr.io/mlflow/mlflow` image lacks the Postgres driver (`psycopg2`) and S3
  client (`boto3`). On deployments whose Postgres volume predates M29, create
  the mlflow user/database once by hand — see `docs/matching.md`
  (MLflow tracking backend).

> Qdrant is gated behind the Compose `future` profile: it does **not** start
> with `make dev-up`. Enable it with `docker-compose --profile future ... up`
> once a consumer ships.

## Adding a service

When adding infrastructure, update:

1. `docker-compose.yml`.
2. `docker-compose.dev.yml` if local ports or bind mounts are required.
3. `docker-compose.prod.yml` if restart or deployment behavior differs.
4. `.env-example` for new configuration.
5. `README.md` and relevant docs.
