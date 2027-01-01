# OpenCareerBazaar

**The open-source job market that finds the jobs that fit you.**

OpenCareerBazaar is an open-source, self-hosted job intelligence and application assistant. It aggregates job ads, deduplicates and versions them, matches roles against a user profile, and helps generate ATS-friendly application material.

This repository is in active build-out. The implemented core is the job pipeline — **ingest → normalize → deduplicate → enhance** — plus a cluster search API, a job-search web UI, resume upload with LLM-based profile extraction, and profile-to-job matching. Product features such as RAG, application assistance, and observability dashboards are planned; see the [roadmap](docs/roadmap.md).

## System overview

```mermaid
flowchart TD
    S[Job Sources] --> I[Ingestion: discovery + scraping]
    I --> Raw[(MinIO / S3 Raw Artifacts)]
    I --> PG[(PostgreSQL)]
    I --> N[Normalization]
    N --> PG
    N --> D[Deduplication]
    D --> PG
    D --> E[Enhancement: LLM gap-fill per cluster]
    E --> PG
    E --> LLM[LiteLLM Gateway]
    LLM --> EXT[External providers - OpenRouter/Gemini default]
    LLM --> OLLAMA[Ollama - local, per-prompt selectable]

    WEB[Next.js Job Search UI] --> API[FastAPI Backend]
    API --> PG

    R[Resume Upload / MinIO] --> DOC[Profile Extraction]
    DOC --> PG
    DOC --> LLM
    WEB --> R

    PG -. planned .-> VDB[(Qdrant - planned retrieval)]
    PG --> M[Matching: LLM scoring, then a trained model per profile]
    M --> PG
    M --> LLM
    M --> MLF[MLflow: training runs and models]
```

The pipeline stages hand work to each other through Postgres outbox tables
(`normalizer_jobs → dedup_jobs → enhancer_jobs`), each drained by a Celery
task, with a beat-scheduled `drain_stalled_outboxes` safety net. Enhancement
is the terminal stage since M21: it runs **after** deduplication and gap-fills
empty fields on the merged, cross-portal `job_clusters` rows with one LLM
call per cluster.

> **Data egress note:** the default chat model `free-llm-pool` routes through
> LiteLLM to **external providers** (OpenRouter/Gemini —
> `OPENROUTER_API_KEY`/`GEMINI_API_KEY`). This applies to cluster
> enhancement **and** profile extraction — uploaded resume text is sent to
> whichever model is configured. Set `DEFAULT_CHAT_MODEL=ollama/qwen3:4b`
> for fully local serving.

Deep-dives: the package READMEs (`packages/<name>/README.md`) and the
feature specs under [`docs/specs/`](docs/specs/).

## Authentication (M25)

The application uses email + password authentication with server-side Postgres sessions.

- **User Registration**: `POST /api/v1/auth/register`
- **Change password**: `POST /api/v1/auth/change-password` (page `/account`);
  ends the user's other sessions
- **Login**: `POST /api/v1/auth/login`
- **Session Cookie**: `ocb_session` (httpOnly, first-party, 14-day rolling TTL)
- **Role-based Access**: Users have roles (`user` or `admin`); admin users can access the pipeline dashboard

### User Management (terminal)

```bash
make user-list                                    # List all users
make user-promote EMAIL=user@example.com          # Promote user to admin
make user-demote EMAIL=user@example.com           # Demote admin to user
make user-reset-password EMAIL=user@example.com   # Generate temporary password, end all sessions
```

See [`docs/specs/M25-user-auth.md`](docs/specs/M25-user-auth.md) for full specification.

## Profiles and matching (M23, M26)

A user profile is built by uploading a resume (M23) and moves through a small
lifecycle. Since M26 it can be **finalized** into an immutable matching subject;
iteration then happens by duplicating into a fresh editable copy.

```mermaid
stateDiagram-v2
    [*] --> empty: create / upload resume
    empty --> extracting: resume parsed, extraction enqueued
    extracting --> ready: extraction succeeded
    extracting --> extraction_failed: extraction error
    extraction_failed --> extracting: re-extract
    ready --> extracting: re-extract
    ready --> ready: manual edit (PATCH)
    ready --> finalized: POST /finalize
    finalized --> [*]: immutable (duplicate to iterate)
```

- Only a `ready` profile can be finalized (`POST /finalize`); any other status
  returns **409**.
- A `finalized` profile is immutable: `PATCH` and `POST /extract` return **409**
  (enforced in the service layer, not just the UI).
- `POST /duplicate` forks any profile with content into a fresh `ready` copy
  (name `"<name> (copy)"`), copying the latest version data as version 1 and the
  `profile_sources` links; the original stays finalized.
- Each profile carries at most one persisted `ClusterFilters` match filter.

Matching (finalization gating, filter semantics incl. the language filter,
privacy/egress) is documented in [`docs/matching.md`](docs/matching.md); the
full multi-milestone design is in
[`docs/specs/M26-M30-job-matching.md`](docs/specs/M26-M30-job-matching.md).

## Module map

```text
opencareerbazaar/
  apps/
    api/                 FastAPI app: routers, SQLAlchemy models, pipeline
                         services (DB-bound), Celery workers, Alembic, demo scripts
    web/                 Next.js job search UI (cluster feed, filters, detail overlay)
  packages/              SQLAlchemy-free domain packages
    shared/              Logging facade, fuzzy matching, text/url utils, enums (leaf)
    ingestion/           Portal config, discovery, scraper drivers, artifact/spool stores
    normalization/       Deterministic + LLM extraction, coercers, canonical contracts
    deduplication/       Cluster contracts, merge strategy, ATS registry, fuzzy title
    enhancement/         Post-dedup LLM gap-fill of merged clusters (M21)
    llm_gateway/         Completion client behind the LiteLLM proxy; embeddings planned
    ai/                  Versioned YAML prompt library (public surface: opencareerbazaar_ai.prompts)
    documents/           Resume parsing + structured profile extraction (M23)
    matching/            Profile-to-job matching: features, scoring, LLM scorer (M26–M30)
  config/                portals.yml (gitignored) + portals.example.yml + reference doc
  docs/                  Matching guide and feature specs
  infra/                 LiteLLM config and infra notes
  scripts/               Host-side demo/bootstrap scripts (see scripts/README.md)
  tests/                 Cross-service integration tests
```

Dependency rules (enforced by `apps/api/tests/test_package_decoupling.py`):
pipeline packages import only `shared` from each other; `normalization` and
`enhancement` may additionally use `ai`/`llm_gateway`; `enhancement` may
import `normalization`; `apps/api` consumes packages through their top-level
public APIs only.

| Area | Primary owner |
|---|---|
| `apps/api` | Backend engineer |
| `apps/web` | Frontend engineer |
| `packages/ai`, `packages/llm_gateway` | AI engineer |
| `packages/ingestion` / `normalization` / `deduplication` / `enhancement` / `documents` | Data/backend engineer |
| `packages/matching` | ML / AI-product engineer |
| `infra` | Platform engineer |
| `docs` | Shared ownership |

## Getting started

```bash
cp .env-example .env   # then set OPENROUTER_API_KEY/GEMINI_API_KEY or a local model
make dev-up            # build + start the development stack
make db-migrate        # apply Alembic migrations
make test              # backend + frontend + package tests, all in Docker
```

The web UI is at `http://localhost:3000`, the API at `http://localhost:8088`,
and the MLflow UI at `http://localhost:5000` (Postgres-backed as of M29; on a
pre-M29 Postgres volume, create its database once — see
[`docs/matching.md`](docs/matching.md)). Qdrant is declared behind the Compose
`future` profile and does not start with `make dev-up`. `make help` lists all
targets.

### Developer demo flow

Walks raw data through every pipeline stage synchronously (no
Celery/Redis needed); each target runs inside the `api` container:

```bash
docker-compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --no-deps postgres minio api web litellm ollama

make db-migrate
make ingest-demo       # scrape enabled portals into Postgres + MinIO
make normalize-demo    # drain queued normalizer_jobs into canonical rows + dedup_jobs
make dedup-demo        # drain pending dedup_jobs, assign clusters, queue enhancer_jobs
make enhance-demo      # drain queued cluster enhancer_jobs (LLM gap-fill, terminal)
```

Per-stage summaries land under `data/processed/<stage>/_summary.json`; the
source of truth is Postgres + MinIO. Each synchronous demo passes the "skip
Celery enqueue" flag and hands off through the persisted outbox chain.
`enhance-demo` makes LLM calls, so it needs `litellm` (and `ollama` for
local models); the other targets need only `postgres`, `minio`, `api`.
Portals are configured in `config/portals.yml` (gitignored; copy
`config/portals.example.yml`, see
[`config/portals-yml-reference.md`](config/portals-yml-reference.md)).

For iterating on a portal config or scraper driver without Docker:
`make ingest-files-demo` and `make normalize-files-demo`.

## Module APIs and entry points

### HTTP (FastAPI, `apps/api`)

- `GET /health` → `{"status": "ok"}`
- `POST /api/v1/clusters/search` — paginated cluster search; additive filters
  (`q` for keywords in title or description, `portal_ids`, and the fields of
  `ClusterFilters`), sort, limit/offset page
  (`ClusterSearchRequest` → `ClusterSearchResponse`).
- `GET /api/v1/clusters/portals` — portals that listed jobs come from
  (`ClusterPortalsResponse`).
- `GET /api/v1/clusters/{cluster_id}` — full cluster record with all member
  job links (`ClusterDetailResponse`).
- `POST /api/v1/resumes` — upload a PDF/DOCX resume (multipart, optional
  `profile_id` to attach to an existing profile); parses text synchronously
  and enqueues `extract_profile`. `GET /api/v1/resumes/{resume_id}`,
  `DELETE /api/v1/resumes/{resume_id}` (soft delete).
- `GET /api/v1/profiles` / `GET /api/v1/profiles/{profile_id}` — list/fetch
  a profile with its latest `profile_versions` data.
- `PATCH /api/v1/profiles/{profile_id}` — save a manual edit as a new
  `profile_versions` row (`source=manual_edit`); **409** on a finalized profile,
  **422** for a work date that is not `YYYY-MM` or `YYYY`.
- `DELETE /api/v1/profiles/{profile_id}` — soft-delete a profile in any status
  together with the resumes no other profile uses (204).
- `POST /api/v1/profiles/{profile_id}/extract` — re-run extraction against
  the profile's most recently parsed resume (202, async); **409** on a finalized
  profile.
- `POST /api/v1/profiles/{profile_id}/finalize` — freeze a `ready` profile into
  the immutable `finalized` state (M26); **409** from any other status.
- `POST /api/v1/profiles/{profile_id}/duplicate` — fork a profile into a fresh
  editable `ready` copy to iterate on a finalized one (201).
- `GET`/`PUT`/`DELETE /api/v1/profiles/{profile_id}/match-filter` — the one
  persisted `ClusterFilters`-shaped match filter per profile (M26). See
  [`docs/matching.md`](docs/matching.md).
- `GET /api/v1/admin/*` — read-only pipeline monitoring (admin role only):
  `pipeline/summary` (per-stage status counts, optional `portal_uid`/`run_uid` scoping),
  `portals`, `portals/{portal_uid}/runs`, `runs/{run_uid}/pages`. Feeds
  the `/admin` dashboard in `apps/web`.

API principles: `/api/v1` prefix, typed request/response schemas, UUID ids.
The matching endpoints (match filter, matches, feedback; M26–M30) are
described in [`docs/matching.md`](docs/matching.md). Other groups (applications,
document generation) are planned.

### Celery tasks (internal, not public APIs)

- Beat: `dispatch_due_full_scans` / `dispatch_due_incremental_scans`
  (discovery scheduling, `DISCOVERY_*` env knobs; both are checked at the
  incremental interval, so a new installation starts its first full scans one
  interval after the scheduler starts; a scan cut off by a restart is resumed at
  the first check that finds the portal due and no new page for an hour),
  `dispatch_due_scrape_jobs` (lease + route scrape work; after each scrape
  `dispatch_next_scrape_job` releases the portal's next job at its request rate),
  `drain_stalled_outboxes` (outbox safety net).
- Pipeline: `run_portal_full_discovery` / `run_portal_incremental_discovery`
  → `scrape_listing` → `normalize_listing` → `deduplicate_version` →
  `enhance_cluster`.
- Documents (independent of the job pipeline, `documents` queue):
  `extract_profile` — turns a parsed resume into a `ProfileData` version via
  one LLM completion call; autoretries on transient gateway failures.

Queue topology and consumers are guarded by
`apps/api/tests/test_celery_queue_topology.py`.

### Package entry points

Each package README documents its public surface; the top-level exports are
the contract (`packages/<name>/README.md`). Prompts live in
`packages/ai/src/opencareerbazaar_ai/prompts/library/` and are versioned YAML.

## Configuration

- `cp .env-example .env`; never commit `.env`.
- Key groups: Postgres/Redis/MinIO connections; LLM gateway
  (`LITELLM_BASE_URL`, `DEFAULT_CHAT_MODEL`, provider keys); crawling
  (`PORTALS_CONFIG_PATH`, robots toggle — user agent and rate limits are
  per-portal in `portals.yml`); fuzzy matching (`FUZZY_*`); logging
  (`LOG_LEVEL`, `LOG_<COMPONENT>_LEVEL` for
  `ingestion|normalization|deduplication|enhancement|documents|matching|api`,
  `LOG_DIR`); scrape spool/dispatch (`SCRAPE_*`); outbox drain
  (`OUTBOX_*`); discovery scheduling (`DISCOVERY_*`); resume upload
  (`S3_BUCKET_DOCUMENTS`, `RESUME_MAX_SIZE_MB`).
- Portal content config: `config/portals.yml` — per-portal discovery,
  scraping, normalization, and enhancement blocks. Reference:
  [`config/portals-yml-reference.md`](config/portals-yml-reference.md).
- Compose: `docker-compose.yml` (base) + `docker-compose.dev.yml` (hot
  reload, bind mounts) + `docker-compose.prod.yml` (deployment rehearsal;
  not a hardened production setup).

## Testing

```bash
make test              # test-api + test-web + test-packages (all in Docker)
make test-integration  # opt-in Docker integration tests (sets *_INTEGRATION_TEST=1)
make format            # ruff format + prettier over the whole repository
make lint              # ruff + mypy + pylint + vulture (api & packages), web lint + knip
```

Per-suite targets exist (`make test-api`, `make test-web`,
`make test-<package>`); see [`tests/README.md`](tests/README.md).
Conventions: unit tests never call real LLMs
(`DeterministicFakeCompletionClient`), Docker only for integration tests.
GitHub runs the same targets on every pull request ([`ci.yml`](.github/workflows/ci.yml)). Before
opening one, run `make format`, `make lint`, `make test`, and
`make test-integration` locally before merging.

## Operational runbook

The short version of day-to-day operations:

- `make dev-up` / `make dev-down` / `make dev-logs`; shells via
  `make api-shell` / `make web-shell`.
- One `worker` container consumes `ingestion`, `normalization`,
  `enhancement`, and `deduplication`; a dedicated `scraper-worker` consumes
  `scraping`; `scheduler` runs Celery beat.
- Logs are plain-text files under `LOG_DIR/<component>/<domain>/<date>.log`
  (bind-mounted to `./logs` in dev). See
  [`packages/shared/README.md`](packages/shared/README.md).
- Every schema change ships as an Alembic migration; `make db-migrate`
  applies, `make db-revision msg="..."` creates.
- `make prod-up` / `make prod-down` rehearse the production overlay.

## Troubleshooting

- **`make test` / `make lint` fail with `ModuleNotFoundError` for a
  `opencareerbazaar_*` package** — the api image predates a new package; run
  `make dev-build` (or `docker-compose ... build api`) and recreate.
- **Beat starts but nothing is scraped** — `PORTALS_CONFIG_PATH` points at a
  missing file by design (logged once, no-op). Copy
  `config/portals.example.yml` to `config/portals.yml` and set `enabled`
  flags.
- **Enhancement rows stuck `queued`** — the worker needs `litellm` up and
  provider keys set; failed rows are re-driven by `drain_stalled_outboxes`
  up to `OUTBOX_DRAIN_MAX_ATTEMPTS`, then stay `failed`
  (`make enhance-demo --retry-failed` equivalent: rerun the demo with
  `--retry-failed`).
- **A pipeline row is stalled in a non-terminal state** — wait one
  `OUTBOX_DRAIN_INTERVAL_SECONDS` tick; the drainer re-enqueues it. Inspect
  `normalizer_jobs`/`dedup_jobs`/`enhancer_jobs.last_error` for the cause.
- **Integration tests skip silently** — they are opt-in; run
  `make test-integration` (sets `INGESTION_INTEGRATION_TEST=1`,
  `NORMALIZATION_INTEGRATION_TEST=1`, and `DOCUMENTS_INTEGRATION_TEST=1`).

## Documentation

- [`docs/matching.md`](docs/matching.md) — matching behavior, filter semantics, privacy and egress
- [`docs/branding.md`](docs/branding.md) — name, tagline, domains and visual ideas
- [`docs/roadmap.md`](docs/roadmap.md) — planned work and long-term vision
- [`docs/specs/`](docs/specs/) — feature specs (user auth, job matching)
- Package/app READMEs — canonical usage docs for each module

## Contributing and license

See [CONTRIBUTING.md](CONTRIBUTING.md) to take part and [SECURITY.md](SECURITY.md) to
report a security problem. OpenCareerBazaar is published under the
[GNU Affero General Public License, version 3](LICENSE): if you change it and let others
use it over a network, you must offer them your source code.

## AI implementation rules

Agent guidance lives in [`AGENTS.md`](AGENTS.md) (with
[`CLAUDE.md`](CLAUDE.md) importing it). All AI-assisted changes follow:
small reviewable changes; tests and docs updated with behavior changes;
typed, linted code; explicit interfaces; no new external services without
Compose/docs/`.env-example` updates; never invent business logic — document
assumptions instead.
