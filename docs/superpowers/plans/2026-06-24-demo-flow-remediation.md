# Demo Flow Remediation

> **Status:** **Implemented** (2026-05-19).
> This document describes the implementation change list for fixing the
> current demo workflow so it runs end to end against the dev Docker
> stack's PostgreSQL and MinIO-backed services. The change set landed in
> the same commit as this status update: new `app.scripts.{ingest,normalize,dedup}_demo`
> modules, refreshed Makefile targets (`ingest-demo`, `normalize-demo`,
> `dedup-demo` route through the api container; `ingest-files-demo` and
> `normalize-files-demo` cover the host-Python iteration scripts),
> updated component docs, and a chained
> `tests/integration/test_demo_flow_e2e.py` integration test.
>
> **Superseded in part (M15+):** the LLM enhancement stage now sits between
> normalize and dedup, so the canonical chain is
> `ingest-demo -> normalize-demo -> enhance-demo -> dedup-demo`. `normalize-demo`
> now leaves queued `enhancer_jobs` (not `dedup_jobs`); `make enhance-demo`
> drains those and creates the pending `dedup_jobs`. References below to
> normalize producing `dedup_jobs` directly reflect the pre-M15 design.

## Goal

Make the documented developer demo flow work end to end:

1. ingest listings into the dev database and raw artifact store
2. normalize queued snapshots into canonical tables
3. deduplicate normalized jobs into clusters
4. write human-readable summary files under `data/processed/`

Assumption: the dev Docker stack is already running and the database has
already been migrated.

## Current problems

The current commands do not form a valid pipeline:

- `make ingest-demo` is a host-Python filesystem demo. It writes raw
  envelopes under `data/raw/ingestion/` and does not persist ingestion
  state to Postgres.
- `make normalize-demo` is also a host-Python filesystem demo. It reads
  from `data/raw/ingestion/`, writes normalized JSON under
  `data/processed/normalization/`, and does not create `job_versions` or
  `dedup_jobs` in Postgres.
- `make dedup-demo` is DB-backed. It expects pending `dedup_jobs` rows in
  Postgres and writes cluster state back to the database.
- The Makefile help text currently groups all demos under "host Python,
  no Docker, no Postgres", which is false for `dedup-demo`.
- The documented flow in `docs/components/deduplication/README.md`
  presents `ingest-demo -> normalize-demo -> dedup-demo` as a working
  sequence, but the first two targets do not feed the third.

## Target behavior

The fixed workflow should be:

```bash
make ingest-demo
make normalize-demo
make dedup-demo
```

with these semantics:

- all three targets run inside the dev API container
- all three targets use the same `.env` and Compose-network service names
- ingestion writes raw artifacts to MinIO/S3 and DB state to Postgres
- normalization drains `normalizer_jobs` from Postgres and persists
  canonical rows plus `dedup_jobs`
- dedup drains `dedup_jobs` from Postgres and persists cluster state
- each stage writes a local summary artifact under `data/processed/`
- each stage exits non-zero on a clear failure condition

## Non-goals

- Do not redesign the ingestion, normalization, or deduplication service
  layers.
- Do not make the demo flow depend on asynchronous Celery timing when a
  synchronous callable already exists.
- Do not remove the existing filesystem package demos; rename or scope
  them instead of overloading one target name with two incompatible
  meanings.

## Implementation change list

### 1. Clarify the command contract

Keep one naming convention per storage model:

- `ingest-demo`, `normalize-demo`, `dedup-demo` become the canonical
  dev-stack demo commands
- existing filesystem-only demos move behind explicit names such as:
  - `ingest-files-demo`
  - `normalize-files-demo`

This avoids the current ambiguity where "demo" sometimes means
filesystem-only and sometimes means DB-backed.

### 2. Add API-side orchestration scripts

Add three scripts under `apps/api/app/scripts/`:

- `ingest_demo.py`
- `normalize_demo.py`
- `dedup_demo.py`

These scripts should be thin wrappers around existing production-backed
services and callables.

#### 2.1 `app.scripts.ingest_demo`

Responsibilities:

- load portal config from `PORTALS_CONFIG_PATH` by default
- support `--config`, `--portal`, and optional `--mode full|incremental`
- call `build_ingestion_service()`
- run one persisted ingestion pass per selected portal
- write `data/processed/ingestion/_summary.json`

Implementation notes:

- use `build_ingestion_service()` so the script writes raw artifacts to
  the configured S3/MinIO store and ingestion state to Postgres
- call service methods synchronously rather than dispatching Celery tasks
- return non-zero if no portals are selected or every selected portal
  yields zero successful scrapes

#### 2.2 `app.scripts.normalize_demo`

Responsibilities:

- query pending `normalizer_jobs`
- optionally filter by `--portal`
- optionally cap work with `--limit`
- call `normalize_listing_callable()` for each job
- write `data/processed/normalization/_summary.json`

Implementation notes:

- do not reimplement normalization persistence logic; reuse
  `normalize_listing_callable()`
- default to the same config path and artifact-store settings the worker
  uses today
- summarize at least:
  - `selected_jobs`
  - `processed`
  - `completed`
  - `failed`
  - `portal_histogram`
- return non-zero when zero matching pending jobs are found for the
  requested scope

#### 2.3 `app.scripts.dedup_demo`

Responsibilities:

- replace or wrap the root-level `scripts/run_dedup_demo.py`
- query pending `dedup_jobs`
- optionally filter by `--portal`
- support `--reset`
- call `DeduplicationService(...).deduplicate_version(...)`
- write `data/processed/deduplication/_summary.json`

Implementation notes:

- preserve the current summary shape where practical
- improve exit behavior so a no-op run is explicit
- keep the mutation semantics identical to the current DB-backed script

### 3. Move demo execution into the API container

Update Makefile targets so the end-to-end demo runs inside Compose:

```make
ingest-demo:
	$(_dev_cmd) exec api python -m app.scripts.ingest_demo

normalize-demo:
	$(_dev_cmd) exec api python -m app.scripts.normalize_demo

dedup-demo:
	$(_dev_cmd) exec api python -m app.scripts.dedup_demo
```

Add consistent portal-scoped variants:

- `ingest-demo-portal portal=<id>`
- `normalize-demo-portal portal=<id>`
- `dedup-demo-portal portal=<id>`

Rationale:

- the current `.env` uses Compose-network hostnames such as `postgres`
  and `minio`, which work naturally inside containers
- running inside `api` removes host-specific dependency drift and avoids
  requiring separate host DB and S3 endpoint overrides

### 4. Keep package-level filesystem demos available

Retain the current root scripts for package iteration:

- `scripts/run_ingestion_demo.py`
- `scripts/run_normalization_demo.py`

But stop advertising them as the upstream path for deduplication.

Makefile targets should reflect their true scope:

- `ingest-files-demo`
- `normalize-files-demo`
- optional portal-scoped variants if still useful

The dedup filesystem equivalent should not be added, because dedup is a
database feature and forcing a fake filesystem-only dedup path would
increase divergence.

### 5. Tighten exit semantics

The demo flow should fail loudly on broken prerequisites:

- `ingest-demo`
  - fail if no portals are selected
  - fail if every selected portal scrapes zero listings
- `normalize-demo`
  - fail if zero pending `normalizer_jobs` match the requested scope
  - fail if any selected job ends in `failed`
- `dedup-demo`
  - fail if zero pending `dedup_jobs` match the requested scope
  - fail if any dedup run errors

This removes the current misleading success mode where `dedup-demo`
prints an empty summary after doing no useful work.

### 6. Write explicit summary artifacts

Standardize local output under `data/processed/`:

- `data/processed/ingestion/_summary.json`
- `data/processed/normalization/_summary.json`
- `data/processed/deduplication/_summary.json`

These files should be treated as developer observability artifacts, not
as the source of truth. The source of truth remains Postgres and MinIO.

### 7. Update documentation

Update the following current-behavior docs in the same change:

- `Makefile` help text
- `README.md`
- `docs/sequence-diagrams.md`
- `docs/components/ingestion/README.md`
- `docs/components/normalization/README.md`
- `docs/components/deduplication/README.md`
- `apps/api/README.md` if it documents local commands

Required corrections:

- stop describing the end-to-end demo as "host Python, no Docker, no
  Postgres"
- document the real storage path for each stage:
  - ingestion: Postgres + MinIO/S3
  - normalization: Postgres + MinIO/S3, plus local summary JSON
  - dedup: Postgres, plus local summary JSON
- mark the dedup worker/task wiring as implemented where the docs still
  call it planned

### 8. Add or update tests

#### 8.1 Unit-level script tests

Add narrow tests for the new script modules:

- portal selection and empty-selection failure for ingestion
- pending-job discovery and empty-queue failure for normalization
- pending-job discovery and `--reset` behavior for dedup

These tests should mock or inject service boundaries where practical.

#### 8.2 Integration coverage

Add one end-to-end integration test that exercises the new dev-stack demo
callables in sequence:

1. run ingestion demo callable against a disposable portal config and
   fake HTTP responses
2. assert `normalizer_jobs` were created
3. run normalization demo callable
4. assert `job_versions` and `dedup_jobs` were created
5. run dedup demo callable
6. assert every current completed job has a `cluster_id`

The repository already has stage-specific integration coverage:

- `tests/integration/test_ingestion_e2e.py`
- `tests/integration/test_normalization_e2e.py`
- `tests/integration/test_dedup_e2e.py`

The new test should verify that the documented developer command flow is
actually connected.

### 9. Rollout order

Implement in this order:

1. add `app.scripts.ingest_demo`
2. add `app.scripts.normalize_demo`
3. move or wrap `dedup_demo` into `app.scripts`
4. update Makefile targets
5. update docs
6. add integration coverage for the full demo chain

This order keeps the DB-backed path working internally before the public
developer commands are switched over.

## Suggested file-level change set

Expected edits:

- `Makefile`
- `README.md`
- `docs/sequence-diagrams.md`
- `docs/components/ingestion/README.md`
- `docs/components/normalization/README.md`
- `docs/components/deduplication/README.md`
- `apps/api/README.md`
- `apps/api/app/scripts/__init__.py`
- `apps/api/app/scripts/ingest_demo.py`
- `apps/api/app/scripts/normalize_demo.py`
- `apps/api/app/scripts/dedup_demo.py`
- `tests/integration/test_demo_flow_e2e.py` or equivalent
- optional narrow unit tests under `apps/api/tests/`

Likely retained but demoted from primary workflow:

- `scripts/run_ingestion_demo.py`
- `scripts/run_normalization_demo.py`
- `scripts/run_dedup_demo.py` if kept as a thin compatibility wrapper

## Acceptance criteria

The remediation is complete when all of the following are true:

- `make ingest-demo` creates persisted ingestion state in Postgres
- `make normalize-demo` consumes real pending `normalizer_jobs` and
  produces canonical job rows plus `dedup_jobs`
- `make dedup-demo` consumes real pending `dedup_jobs` and assigns
  clusters
- the three commands can be run sequentially against the running dev
  stack with no manual environment-variable rewriting on the host
- the component docs and Makefile help text describe the same flow
- an automated integration test covers the three-stage chain

## Open decisions

Small decisions still to make during implementation:

- whether the filesystem-only targets should remain in `help` output or
  move to a smaller "package demos" subsection
- whether the root `scripts/run_dedup_demo.py` should remain as a
  compatibility shim or be replaced entirely by `python -m
  app.scripts.dedup_demo`
- whether `ingest-demo` should default to `config/portals.example.yml`
  for convenience or require the operator to opt in through
  `PORTALS_CONFIG_PATH`

Recommended default:

- keep `PORTALS_CONFIG_PATH` as the primary default for the container
  path
- allow `--config config/portals.example.yml` for explicit demo use
- document that choice plainly so the command never silently crawls more
  portals than the operator intended
