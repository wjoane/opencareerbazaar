# Infrastructure

This folder contains local infrastructure configuration for the development and production-style Docker stacks.

## Current services

- PostgreSQL for relational data.
- Redis for queues and cache.
- Qdrant for vector search.
- MinIO for S3-compatible object storage, as the maintained fork
  [`pgsty/silo`](https://github.com/pgsty/silo): MinIO ended its open-source releases and
  deleted its public images in 2026. Settings, commands and stored data are the same.
- LiteLLM as the model gateway. `litellm/log_redaction.py` masks every configured
  `*_API_KEY` and `*_MASTER_KEY` value in its log, because Gemini keys travel in the
  request URL and LiteLLM's own masking misses the newer key format.
- Ollama for local model serving. Not started on servers.
- Caddy on servers only: HTTPS, the shared password and the maintenance page
  (`caddy/`). It sends `/api/*` to the API and everything else to the web app.
- MLflow for experiment tracking (M29). Tracking store: a dedicated Postgres
  database created by `postgres/init/02-mlflow.sh`; artifacts: the MinIO models
  bucket. The image is built locally from `mlflow/Dockerfile` because the stock
  `ghcr.io/mlflow/mlflow` image lacks the Postgres driver (`psycopg`) and S3
  client (`boto3`). On deployments whose Postgres volume predates M29, create
  the mlflow user/database once by hand — see `docs/matching.md`
  (MLflow tracking backend).

> Qdrant is gated behind the Compose `future` profile: it does **not** start
> with `make dev-up`. Enable it with `docker-compose --profile future ... up`
> once a consumer ships.

## Servers

`deploy/` has the deployment scripts and the templates of the server settings. Setup and
runbook: [`docs/operations.md`](../docs/operations.md).

## Image versions

Every image has an exact version, never `latest`. LiteLLM and the MinIO fork also have a
digest, because whoever can publish a tag can replace it: on 21 October 2026 LiteLLM's
`main-latest` and `v1.107.0` [contained malware](https://docs.litellm.ai/blog/security-incident-oct-21-2026)
for about two hours. Before updating LiteLLM, verify the new image with `cosign` as that
page describes, and wait a few days after its release.

## Adding a service

When adding infrastructure, update:

1. `docker-compose.yml`.
2. `docker-compose.dev.yml` if local ports or bind mounts are required.
3. `docker-compose.server.yml` for its restart policy, and its port if it needs a tunnel.
4. `.env-example` for new configuration.
5. `README.md` and relevant docs.
