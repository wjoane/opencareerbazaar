# Ingestion iterations 8 – 11: decision log

Captured 2026-05-15 while shipping the four deferred steps that the
component README listed at the end of iteration 7
(`docs/components/ingestion/README.md`):

| Step | Iteration | Outcome  |
|------|-----------|----------|
| 7b   | 8         | `S3ArtifactStore` (AWS S3 + MinIO)                  |
| 8    | 9         | SQLAlchemy 2 models + Alembic bootstrap             |
| 9    | 10        | Celery tasks + `IngestionService`                   |
| 10   | 11        | End-to-end integration test through Docker compose  |

This document records *why* each iteration looks the way it does — the
trade-offs are not always self-evident from the code, and a future
contributor revisiting this work should not have to re-derive them.

---

## Cross-iteration: ordering + commit cadence

**Decision.** Tackle the deferred items as four separate iterations,
committed one per logical unit, in this order:

1. iteration 8 — `S3ArtifactStore` (standalone; no DB dependency);
2. iteration 9 — Postgres state + Alembic bootstrap (foundation);
3. iteration 10 — Celery tasks + `IngestionService` (depends on 9);
4. iteration 11 — E2E integration test (depends on 8 + 9 + 10).

**Why.** The existing project history (iterations 1 – 7) already
followed a "one focused commit per added capability + an appended
README status note" pattern. Bundling four major additions into one
mega-commit would obscure what each one adds and make `git bisect`
unhelpful. Splitting the work matches the project's existing review
cadence.

**Trade-off.** Each commit individually leaves intermediate states
that don't yet exercise the *complete* deferred pipeline (e.g.,
iteration 8 ships an S3 store that nothing in the API uses yet —
filesystem is still the default until iteration 10). That's a
deliberate cost: each commit is reviewable on its own without
requiring the reader to hold all four iterations' context in their
head.

---

## Iteration 8 — `S3ArtifactStore`

### `boto3` as optional extra, not a base dependency

**Decision.** `boto3` is shipped as the `[s3]` extra in
`packages/ingestion/pyproject.toml`. The package never imports it
directly. `S3ArtifactStore.__init__` accepts any duck-typed client
satisfying the `S3Client` protocol; a helper `boto3_client_from_env`
imports `boto3` lazily for production callers.

**Why.**

* `boto3` is heavy (transitively pulls in `botocore`, `s3transfer`,
  `urllib3`, `jmespath`, `python-dateutil`, `six`). Most consumers of
  `jobfitengine_ingestion` only need the filesystem store. Forcing
  them to install `boto3` is an avoidable cost.
* Unit tests can construct a fake S3 client inline (see
  `tests/test_s3_store.py`) so neither `boto3` *nor* `moto` is a
  test-time dependency, keeping the test suite fast (< 0.5s for all
  87 package tests) and self-contained.
* The pattern matches `playwright`, which is also an extra
  (`[playwright]`).

**Trade-off.** Callers who construct `S3ArtifactStore` directly with
a real `boto3` client must install the extra themselves. We mitigate
that by exposing `boto3_client_from_env` as a one-line constructor
that emits a clear `ImportError` if the extra is missing.

### Storage key shape mirrors `FilesystemArtifactStore`

**Decision.** `S3ArtifactStore.put()` returns a `RawSnapshot` whose
`storage_key` is *prefix-relative* (e.g.
`demo/2026/05/14/abc123/snap-1.json`), not a full `s3://...` URL.
The actual S3 key includes the configured prefix (`ingestion` by
default).

**Why.** Recorded keys remain valid across a filesystem → S3 swap
(or vice-versa). Postgres stores the key once and never needs to
know which backend the artifact lives in. Operators can move portals
between backends without rewriting the snapshot table.

### Path-traversal defences

**Decision.** Both `put()` (via `is_valid_portal_id`) and `get()`
(via `_has_traversal`) reject keys that could escape the configured
prefix. Mirrors the same checks already in place for the filesystem
store.

**Why.** A misconfigured caller (or a hand-crafted
`RawScrapeResult`) must not be able to write outside the
portal-scoped subtree, and `get()` must not let a malicious
`storage_key` resolve to a sibling prefix. The cost of these checks
is negligible and the failure mode of skipping them is silent S3 key
corruption.

---

## Iteration 9 — Postgres state + Alembic bootstrap

### `Uuid` portable type, not `UUID(as_uuid=True)`

**Decision.** Every primary / foreign key column uses `sa.Uuid()` (the
SQLAlchemy 2 portable type), not `sqlalchemy.dialects.postgresql.UUID`.

**Why.** `sa.Uuid` renders as `UUID` on Postgres and `CHAR(32)` on
SQLite. We need both backends to work because:

* SQLite is the *only* DB available for fast unit tests
  (`apps/api/tests/test_ingestion_models.py`,
  `apps/api/tests/test_ingestion_service.py`);
* Postgres is the production target.

Pinning to the Postgres-specific UUID type would force every unit
test to spin up a Postgres container, dramatically slowing the inner
dev loop. The `AGENTS.md` rule "Use UUID primary keys unless a
specific reason exists" doesn't require the dialect-specific type.

### Lazy engine + `SessionLocal` proxy

**Decision.** `apps/api/app/db/session.py` constructs the engine and
session factory lazily (`get_engine()`, `get_session_factory()`).
`SessionLocal` is a thin callable proxy that defers both until first
invocation.

**Why.** Importing `app.db` (or any module that transitively imports
it) would otherwise eagerly call `create_engine(settings.database_url)`.
The Postgres dialect imports `psycopg` inside `create_engine`, which
fails immediately if the production driver isn't installed. That broke:

* unit tests against SQLite when the local dev venv had only
  `sqlalchemy` + `alembic` installed;
* Alembic offline mode and `--help` invocations that should never
  touch a socket;
* future contexts (CLI subcommands, type-checking runs) that need
  to import models without the DB driver.

The lazy pattern keeps every "import-only" path free of side effects
without changing the call site of `SessionLocal()` elsewhere.

### Cyclic FK between snapshots ↔ listing refs

**Decision.** The migration creates `source_listing_refs` *without*
its FK to `raw_listing_snapshots`, then creates
`raw_listing_snapshots`, then adds the back-reference FK via
`op.batch_alter_table`.

**Why.** Both tables reference each other
(`source_listing_refs.latest_snapshot_uid` →
`raw_listing_snapshots.id` and
`raw_listing_snapshots.source_listing_ref_uid` →
`source_listing_refs.id`). There is no table-creation order that
satisfies both FKs inline. `batch_alter_table` is Alembic's
backend-portable solution: on Postgres it emits a plain
`ALTER TABLE ... ADD CONSTRAINT`; on SQLite it falls back to the
copy-and-move pattern (because SQLite has no `ALTER TABLE ... ADD
FOREIGN KEY`).

### Alembic env.py honours caller-set URL

**Decision.** `alembic/env.py` sets `sqlalchemy.url` from
`settings.database_url` *only if* the caller has not already
configured one. Tests set their own URL before invoking
`command.upgrade(cfg, "head")`.

**Why.** Without that fallback ordering, `cfg.set_main_option(
"sqlalchemy.url", url)` in a test was being overwritten by env.py's
import-time assignment, and migrations ran against the production
Postgres URL even from a SQLite-backed test.

### No `MetaData(naming_convention=...)`

**Decision.** Constraint names are hand-written on each model rather
than derived from a metadata naming convention.

**Why.** The naming convention belongs in iteration 12 (when more
models exist and the conventions matter project-wide). Picking it
unilaterally here would make future renames louder for no benefit.
For the six ingestion tables, explicit names are clearer and easier
to audit in migration diffs.

---

## Iteration 10 — Celery tasks + `IngestionService`

### Service layer, not "repository" abstraction

**Decision.** A single `IngestionService` class wraps `IngestionPipeline`
with SQLAlchemy persistence. Helper methods (`_upsert_portal`,
`_upsert_listing_ref`, `_record_snapshot`) take a `Session` parameter
directly — no `PortalRepository` / `ListingRefRepository` /
`ScrapeJobRepository` / `SnapshotRepository` / `NormalizerJobRepository`
indirection.

**Why.** SQLAlchemy 2's session is *already* the repository pattern.
Wrapping it in a stack of one-method classes adds five files
without adding testability (the service is just as easy to mock /
substitute) or capability. The service is small enough (~370 lines)
to read top-to-bottom and trace the full persistence path.

If the service grows another major code path (e.g., a normalizer
service that also lives in the API and would benefit from sharing
upsert helpers), splitting will be a mechanical refactor.

### Tasks reload `portals.yml` on every invocation

**Decision.** Each Celery task calls `load_portal_config(
settings.portals_config_path)` and `build_ingestion_service()` on
every invocation rather than caching at module load.

**Why.** A long-lived Celery worker process should pick up config
changes without a redeploy — the config file is the operator
contract, and stale workers running against an old definition is a
class of subtle bug we want to avoid by construction. The load is
small (single YAML parse + Pydantic validation) and only happens once
per task execution.

**Trade-off.** Marginal extra parsing cost per task. We accept it.

### `scrape_listing(scrape_job_id)` deferred

**Decision.** The README listed five task names; we ship four. The
missing one is `scrape_listing(scrape_job_id)` — per-listing retry.

**Why.** The current `run_portal_full_scan` task scrapes every
discovered listing inside a single Celery task, and the pipeline
already catches per-listing failures (a bad listing doesn't blow up
the run). A separate retry surface only adds value when production
shows that some portals routinely have a small subset of flaky
listings that benefit from per-listing retry budgets. Today that's
hypothetical, so we add the hook when the need is observed.

### Celery beat 60s tick + idempotent dispatcher

**Decision.** Celery beat invokes `dispatch_due_portal_scans` every
60 seconds. The dispatcher consults the persisted `ingestion_runs`
table — it skips portals with a `status='running'` run already, and
schedules incremental scans only after `interval_minutes` have
elapsed.

**Why.** Duplicate beat ticks (a deploy that runs two `beat`
processes briefly, a manual trigger overlapping with the scheduled
one) must not double-schedule a portal. Reading state from Postgres
is the only safe source of truth — a Celery-internal lock would only
cover *this* worker process, not concurrent ones.

### Policy factory plumbed through to rescrape

**Decision.** `IngestionService.__init__` accepts an optional
`policy_factory` parameter that is reused for both the pipeline's
fetches *and* the one-off rescrape fetch.

**Why.** Initial implementation constructed `PolicyHttpClient(http,
portal)` inline inside `rescrape_listing`. Tests had to mock the
pipeline's `_policy_factory` *and* somehow bypass the inline
construction — awkward and easy to forget. Hoisting the policy
factory to the service surface gave both paths a single seam where
the `passthrough_policy` test fixture can disable rate limiting and
robots.txt for unit tests.

---

## Iteration 11 — End-to-end integration test

### Skip-by-default, opt-in via `INGESTION_INTEGRATION_TEST=1`

**Decision.** Integration tests skip unless `INGESTION_INTEGRATION_TEST=1`
is set *and* the required ports answer (Postgres at `DATABASE_URL`,
MinIO at `S3_ENDPOINT_URL`). `make test-integration` exports the flag
inside the API container.

**Why.** `pytest tests/integration/` is invoked by `pytest` from the
repo root in casual workflows (IDE runners, CI smoke tests, exploration).
If the integration test failed loudly when services weren't running,
every casual `pytest` invocation outside Docker would show a red bar.
The skip-by-default model makes the tests opt-in by intent, not by
accident.

The service-port reachability check (`socket.create_connection`)
adds a second skip layer for the case where someone has the env
flag set but happens not to have the services up — still better than
a confusing connection error in the middle of the test.

### Celery task callable, not `task.delay()`

**Decision.** The second integration test invokes
`run_portal_full_scan.run(_PORTAL_ID)` synchronously — the underlying
Python function, not the broker dispatch.

**Why.** Testing the task → service → pipeline chain does not require
a live broker. Spinning up Redis for this test would add another
service dependency (and another reachability check). The plain
callable exercises everything that matters for correctness:
`_find_portal` config load, `build_ingestion_service` factory hook,
the service's persistence path, the artifact write. The only thing
the broker would add is "does it serialize across the wire", which is
a Celery concern, not an ingestion one.

### `monkeypatch` `build_ingestion_service` instead of patching settings

**Decision.** The Celery task test monkeypatches
`app.workers.ingestion_tasks.build_ingestion_service` to return a
pre-wired test service rather than letting the factory build the
production one.

**Why.** The production factory constructs a real `boto3` client
pointed at MinIO. The test already constructs an `S3ArtifactStore`
of its own (with the same MinIO client) for the synchronous service
test — reusing that store across both tests means we only verify one
S3 path and the assertions can be specific. Monkeypatching the
factory is a clean seam: it does not perturb any global state, the
patch is automatically reverted at the end of the test, and the test
explicitly documents which dependency it's substituting.

### Idempotent cleanup via cascade delete

**Decision.** Each integration test wraps its work in
`with _cleanup_after(session_factory, _PORTAL_ID):` which deletes
the test portal at exit. The portal's FK relationships use
`ondelete="CASCADE"`, so the delete cascades to runs, listing refs,
snapshots, scrape jobs, and normalizer jobs.

**Why.** The dev compose Postgres is shared across many test runs.
Without cleanup, the test would either pollute the database (running
forever in CI), fail on the second run (uniqueness constraints), or
require a `truncate` step that risks deleting unrelated data. The
cascade-delete approach is precise (only touches this test's portal),
idempotent (safe to re-run), and doesn't require special permissions.

The artifacts written to MinIO during the test are *not* cleaned up
by the cascade. We accept that for now — the MinIO bucket is reset
when `make clean` removes the volumes, and the cumulative footprint
of integration runs is small (a few KB per run). A future cleanup
pass can extend `_cleanup_after` to enumerate snapshots and call
`client.delete_object` before the cascade if the cost grows.
