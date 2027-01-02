# API application

Status: Core features implemented (auth, cluster search, profiles, matching; applications planned).

The API application is the backend entry point for OpenCareerBazaar. Today it exposes:
- `GET /health`, cluster search/detail endpoints (`POST /api/v1/clusters/search`, `GET /api/v1/clusters/{cluster_id}`)
- User authentication (`POST /api/v1/auth/register`, `POST /api/v1/auth/login`, `POST /api/v1/auth/logout`)
- Resume/profile routes (upload, extraction, editing, finalize/duplicate lifecycle, and the per-profile match filter — see [`docs/matching.md`](../../docs/matching.md))
- Matches with scores, statistics and feedback for a finalized profile (`/api/v1/profiles/{profile_id}/matches`)
- Read-only admin monitoring endpoints under `/api/v1/admin` (admin role only; see the root README's HTTP section)

It also runs the full background pipeline — ingestion, normalization, deduplication, and enhancement workers — plus profile extraction and matching. Product routes for applications and generated documents are planned.

## Responsibilities

- Expose HTTP APIs for the web app.
- Coordinate the ingestion → normalization → deduplication → enhancement pipeline through Celery.
- Persist ingestion state, canonical job records, and deduplication clusters.
- Call domain services in `packages`.
- Validate request and response schemas.

## Architecture

```text
routers -> services -> repositories -> database
                  -> package clients -> Qdrant, Redis, LiteLLM, MinIO
```

The health and clusters routers are registered today. Route handlers stay thin; business logic belongs in service classes.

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
- **argon2-cffi**: Argon2id password hashing (OWASP-recommended, no 72-byte truncation)
- **email-validator**: RFC-compliant validation backing Pydantic's `EmailStr` on auth request schemas

## Local commands

Run from the repository root:

```bash
make dev-up
make test-api
make db-migrate
```

End-to-end developer demo (Postgres + MinIO/S3 backed, runs inside the
`api` container):

```bash
make ingest-demo       # python -m app.scripts.ingest_demo
make normalize-demo    # python -m app.scripts.normalize_demo
make enhance-demo      # python -m app.scripts.enhance_demo
make dedup-demo        # python -m app.scripts.dedup_demo
```

Each stage writes a per-stage summary to `data/processed/<stage>/_summary.json`
on the host; the durable state of record lives in Postgres and MinIO.
The package-iteration demos (`make ingest-files-demo` /
`make normalize-files-demo`) run host-Python and remain useful for
testing a portal config or scraper driver without spinning up Docker.

## Testing

- Unit tests live in `apps/api/tests`.
- Cross-service tests live in `tests/integration`.
- Tests must not call real LLMs by default.
- Use fake LLM clients and fixed fixtures for deterministic tests.

## Dependency versions

`constraints.txt` in the repository root fixes the exact version of every Python
dependency; `constraints-dev.txt` does the same for the tools that only the development
image has. The Dockerfile applies both to all installs. After adding or updating a
dependency, rebuild the image and refresh the file as described at its top.
