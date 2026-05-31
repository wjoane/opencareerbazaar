# Ingestion Decoupling (M7) — Design Spec

**Date:** 2026-05-30
**Status:** Approved
**Branch:** `feature/M7-ingestion-decoupeling`

## 1. Context

The ingestion component (M1) is "complete" but **couples discovery and scraping inside one
Celery task**. `run_portal_full_scan(portal_id)` calls `IngestionPipeline.run_full()`, which
discovers every listing **and** scrapes each one synchronously, then
`IngestionService._persist_run_results()` writes all snapshots, listing refs, and normalizer
jobs in a single closing transaction.

Two structural facts make M7 mostly an *activation*, not a rewrite:

- **`scrape_jobs` is a dormant table.** It is created in `0001_ingestion_state.py` and
  exercised only by `apps/api/tests/test_ingestion_models.py`. The service never writes it —
  `service.py` does not import the `ScrapeJob` ORM model, and every
  `_record_snapshot(..., scrape_job_id=None)` is hard-coded `None`. The README already names
  `scrape_listing(scrape_job_id)` as a "deferred" hook.
- **The package already separates discovery from scraping.** `IngestionPipeline._run()` calls
  `DiscoveryService.run_full/run_incremental()` (producing `run.listings`) and then loops a
  per-listing scrape. `IngestionService.rescrape_listing()` already demonstrates the full
  single-listing path: scrape one → hash-compare → enqueue a normalizer job only on change.

The coupling that disappears under decoupling is the **in-process `fetch_cache`**
(`pipeline.py:144`) shared between discovery and the scraper. For single-endpoint portals
(one JSON/RSS response holds every job's full detail) that cache is what makes "one HTTP
request enough"; once discovery and scraping run in separate processes, a naive per-listing
scraper would re-fetch the same endpoint once per listing.

## 2. Objective

Split ingestion into a durable **producer** and independent per-listing **consumers**:

- **Discovery (producer)** paginates a portal, upserts `source_listing_refs`, and **commits
  queued `scrape_jobs`** in Postgres. It performs no detail scraping.
- **Scraper workers (consumers)** each claim **one `scrape_jobs` row at a time**, scrape that
  listing, write a raw snapshot, enqueue a `normalizer_job` **only on content change**, and
  mark the job `completed`, `failed`, or retry (requeued with backoff).
- **Postgres is the recoverable source of truth.** Celery/Redis carry only dispatch signals.
  Restarts resume queued work; failures retry per listing; per-portal rate limits and
  concurrency are enforced independently of discovery.

**Non-goals (unchanged):** scraping drivers' field semantics, hashing, the durable raw-artifact
store, deduplication, and normalization are untouched except at their queue seams. The package
`IngestionPipeline` remains the in-process path for demos and tests.

## 3. Decisions Log

| # | Decision | Rationale |
|---|---|---|
| D1 | **Dispatch:** Postgres durable queue + beat-driven Celery dispatcher. The dispatcher selects eligible jobs (`FOR UPDATE SKIP LOCKED`), leases them, and routes `scrape_listing.delay(job_id)`; the worker validates the lease and executes one row. | Matches the existing `dispatch_due_portal_scans` pattern. Keeps the queue durable in Postgres (lost Redis ≠ lost work) and puts the per-portal gate in one place. Chosen over worker-direct-poll (no per-job Celery visibility) and Celery-message-per-listing (Redis holds the queue). |
| D2 | **Rate limits:** DB-gated. Per-portal **concurrency** = count of `in_progress` `kind=remote` jobs; **requests/minute** = a persistent per-portal `next_remote_release_at` gate. Only `kind=remote` jobs are gated. `PolicyHttpClient` stays as a per-worker safety net. | Limits live in Postgres, enforced independently of discovery, on a single shared `scraping` queue. Internal spool reads are not portal hits and must not consume the budget. |
| D3 | **Self-contained portals:** an **explicit per-portal** `scraping.input: remote \| feed_split` field, never runtime-inferred. Both modes produce **one scrape_job per listing**. | Honors the user's "one row per listing" model uniformly; keeps behavior predictable and config-driven. |
| D4 | **Shared medium for `feed_split`:** the **object store** (MinIO now, S3 later; filesystem in demo/tests) via a new thin **spool interface** (`put_part`/`open_part`/`delete_part`), in a separate `ingest-spool` bucket/prefix with a lifecycle TTL. | Removes any shared-volume requirement, gives dev→prod parity, reuses existing storage clients, and degrades to local files in the filesystem-backed demo. The existing `RawArtifactStore` is snapshot-shaped and has no `delete`, so it is not reused directly. |
| D5 | **Retry/backoff persisted in DB:** `attempts`, `max_attempts`, `available_at` (backoff), `lease_expires_at` (visibility timeout). Outcomes map to `completed` / `failed` (terminal) / requeue. | Survives restarts; Celery's in-memory retry would not. |
| D6 | **Idempotency:** a partial unique index — *at most one open job per listing* — `UNIQUE(source_listing_ref_uid) WHERE status IN ('queued','in_progress')`. | The existing `(run_uid, source_listing_ref_uid)` constraint cannot span discovery runs. |
| D7 | **`IngestionRun` becomes a discovery run** (`listings_discovered` + new `listings_enqueued`). Scrape outcomes live on `scrape_jobs`. | Scraping is now asynchronous; a run can no longer carry a final scraped count. |
| D8 | **Enqueue policy preserved:** full scan enqueues every discovered active listing (consumer dedups by content hash); incremental enqueues new-only (`stop_when_seen`). | Decouple without silently changing crawl behavior (AGENTS.md). Freshness-window optimization deferred. |
| D9 | `kind` and `status` stay **`String`**, matching the existing ingestion-state columns. | Consistency within the operational queue schema; native Postgres enums are reserved for canonical/normalized tables per team preference. |
| D10 | **Clean cutover** on the feature branch; no back-compat shim for the monolithic task. | Prototype, single migration forward. The package pipeline is retained for demos/tests. |
| D11 | **Recorded source = the original remote URL** (`source_listing_refs.canonical_url`), never the spool key. | The spool location is a transport detail; provenance must be stable. |

## 4. Architecture & Data Flow

```text
beat: dispatch_due_portal_scans (60s)                              [queue: ingestion]
  └─ run_portal_full_discovery / run_portal_incremental_discovery  [PRODUCER]
       DiscoveryService.run_* → upsert source_listing_refs
       feed_split? split feed → spool.put_part(part)  (per listing)
       INSERT scrape_jobs(queued, kind, input_ref)  ON CONFLICT DO NOTHING
       COMMIT  (NO detail scraping)

beat: dispatch_due_scrape_jobs (Ns)                               [SCRAPE DISPATCHER]
  ├─ reclaim in_progress whose lease_expires_at < now → queued
  └─ per portal: gate by concurrency (in_progress count) + rpm (next_remote_release_at)
       SELECT eligible queued jobs FOR UPDATE SKIP LOCKED → lease (in_progress)
       → scrape_listing.delay(job_id)                            [queue: scraping]

scrape_listing(scrape_job_id)                                    [CONSUMER, queue: scraping]
  validate lease → load bytes by kind:
     remote → policy-gated fetch (portal hit)        |  spool → spool.open_part (no hit)
  map fields → RawScrapeResult (source = remote URL)
  hash changed? → RawArtifactStore.put + INSERT normalizer_jobs(queued)
                : bump last_checked_at
  finalize: completed | requeue(retry, available_at=now+backoff) | failed(dead-letter)
  cleanup: delete spool part on completed/failed; KEEP on requeue
```

Components:

- **`DiscoveryRunService`** (producer) — discovery + ref upsert + (feed_split) split + enqueue.
- **`ScrapeDispatchService`** — reclaim, gate, lease, route.
- **`ScrapeWorkerService`** (consumer) — claim-validate, load, map, snapshot, normalizer, finalize, cleanup.
- **Spool store** — ephemeral per-listing input blobs (object store / filesystem).
- **`RawArtifactStore`** — unchanged durable snapshot output.

## 5. Schema — Tables

A new Alembic migration (`*_ingestion_decoupling`, chained from the current head) alters two
tables. `scrape_jobs` has no production rows (dormant), so new non-null columns use a transient
server default.

### 5.1 `scrape_jobs` — added columns

| Column | Type | Null | Default | Purpose |
|---|---|---|---|---|
| `kind` | `String(16)` | no | `'remote'` | `remote` (portal fetch) \| `spool` (internal blob) |
| `input_ref` | `String(2048)` | no | — | remote detail URL (kind=remote) or spool object key (kind=spool) |
| `available_at` | `DateTime(tz)` | no | now | next-eligible time (backoff + rpm spacing); dispatcher filters on it |
| `max_attempts` | `Integer` | no | `5` | dead-letter threshold (`settings.scrape_job_max_attempts`) |
| `lease_expires_at` | `DateTime(tz)` | yes | — | visibility timeout; lets the dispatcher reclaim a crashed worker's row |
| `locked_by` | `String(128)` | yes | — | lease owner (`'dispatcher'` then worker id), for debugging |
| `source_page_url` | `String(2048)` | yes | — | provenance for feed_split (the feed URL the part came from) |

Existing columns reused as-is: `status` (`queued|in_progress|completed|failed|skipped`),
`attempts`, `last_error`, `driver`, `scheduled_at`, `started_at`, `completed_at`,
`run_uid` (nullable), `portal_uid`, `source_listing_ref_uid`.

### 5.2 `scrape_jobs` — indexes / constraints

```sql
-- one open job per listing (the real idempotency guard)
CREATE UNIQUE INDEX uq_scrape_jobs_open_per_listing
  ON scrape_jobs (source_listing_ref_uid)
  WHERE status IN ('queued', 'in_progress');

-- dispatcher eligibility scan
CREATE INDEX ix_scrape_jobs_dispatch ON scrape_jobs (status, available_at);
```

Partial indexes are supported on both Postgres and SQLite (tests). The existing
`uq_scrape_jobs_run_listing` and `ix_scrape_jobs_status` are kept; lease reclaim filters
`status='in_progress'` (covered by `ix_scrape_jobs_status`) on `lease_expires_at`.

### 5.3 `ingestion_portals` — added column

| Column | Type | Null | Default | Purpose |
|---|---|---|---|---|
| `next_remote_release_at` | `DateTime(tz)` | yes | — | persistent per-portal rpm gate; the dispatcher releases the next `remote` job only when `now ≥ next_remote_release_at` |

### 5.4 `ingestion_runs` — added column

| Column | Type | Null | Default | Purpose |
|---|---|---|---|---|
| `listings_enqueued` | `Integer` | no | `0` | scrape_jobs produced by this discovery run |

`listings_scraped` / `listings_partial` / `listings_failed` remain on the table but are no
longer written by the discovery path (scrape outcomes are queried from `scrape_jobs`). `mode`
stays `full|incremental`; the standalone `rescrape` run mode is retired (rescrape folds into
the consumer — §9.3).

## 6. Per-Portal Configuration

A new field on `ScrapingConfig` (`packages/ingestion/.../config.py`):

```yaml
scraping:
  input: remote        # remote (default) | feed_split
  driver: json_api
  detail_url_template: "..."   # required for input=remote
  detail_select: {...}          # required for input=feed_split
  fields: {...}
```

Validation (Pydantic model validator):

| `input` | Requires | Meaning |
|---|---|---|
| `remote` | `detail_url_template` resolvable per listing | each listing has its own remote detail URL; the consumer fetches it |
| `feed_split` | `detail_select` (the per-listing selector within the feed) | discovery fetches the feed once, splits it per listing, and spools each part; the consumer maps from the spooled part |

Portal mapping (current `portals.example.yml`):

| Portal | `input` |
|---|---|
| lever-palantir, realworkfromanywhere, workew, actiris-brussels | `remote` |
| ashby-demo, weworkremotely, remotive | `feed_split` |

This field is **explicit and config-time** — it is never inferred from the shape of
`detail_url_template` at runtime (D3).

## 7. Spool Store (shared object medium)

A new thin interface in `packages/ingestion/.../storage/` for **ephemeral per-listing input
blobs**, distinct from the durable `RawArtifactStore`:

```python
class SpoolStore(Protocol):
    def put_part(self, key: str, data: bytes, *, content_type: str) -> str: ...
    def open_part(self, key: str) -> bytes: ...
    def delete_part(self, key: str) -> None: ...
```

- **Backends:** `FilesystemSpoolStore` (demo/tests; parts are local files under a spool root)
  and `S3SpoolStore` (MinIO/S3; reuses the existing `S3Client` protocol, extended with
  `delete_object`).
- **Namespace:** a dedicated bucket/prefix `ingest-spool` (config:
  `settings.scrape_spool_bucket` / `scrape_spool_prefix`), separate from durable `raw/`
  snapshots. Key shape: `{prefix}/{portal_id}/{run_id}/{external_id}.{ext}`.
- **Lifecycle:** explicit `delete_part` on terminal job outcomes (§9.3) **plus** an object
  lifecycle TTL (`scrape_spool_ttl_seconds`) as an orphan backstop. The filesystem demo clears
  its spool root at start. This replaces the custom reaper considered earlier.

The durable snapshot store (`RawArtifactStore`) is unchanged and is still where the **output**
snapshot is written.

## 8. Scrape-Job Lifecycle, Retry & Idempotency

### 8.1 State machine

```text
queued ──claim/lease──► in_progress ──┬─► completed
   ▲                                   ├─► failed        (terminal / dead-letter)
   └────── requeue (retry) ────────────┘
            available_at = now + backoff(attempts)
```

`queued` covers both first attempt and post-backoff retry (the open-job index still holds — a
retrying job keeps the listing's single open slot, so discovery will not duplicate it).

### 8.2 Outcome → action

| Consumer outcome | Job row | Listing | Spool part |
|---|---|---|---|
| **completed** | `status=completed`, `completed_at=now` | snapshot linked / `last_checked_at` bumped | deleted |
| **retry** (transient) | `status=queued`, `attempts+=1`, `available_at=now+backoff`, lease cleared | `last_checked_at` bumped | **kept** |
| **failed** (terminal) | `status=failed`, `last_error` set | gone (404/410) ⇒ `possibly_inactive → inactive` | deleted |

`attempts ≥ max_attempts` forces `failed` regardless of error class (dead-letter).

### 8.3 Failure classification

| Class | Triggers | Action |
|---|---|---|
| Transient → **retry** | network error, timeout, HTTP 429, HTTP 5xx, transient spool/storage read error | requeue with backoff |
| Gone → **failed + inactivate** | HTTP 404, 410 | dead-letter; flip listing `inactive` |
| Permanent → **failed** | parse/field-mapping error, driver-config error, HTTP 4xx (≠429), missing spool object | dead-letter immediately |

### 8.4 Backoff

`backoff(attempts) = min(base * 2^(attempts-1), cap)` with full jitter; `base =
settings.scrape_retry_backoff_base_seconds` (default 60), `cap` default 3600.

### 8.5 Lease / reclaim

On dispatch the row is set `in_progress`, `lease_expires_at = now + scrape_lease_seconds`
(default 600), `locked_by`. The worker may extend the lease for long scrapes. The dispatcher's
reclaim step returns any `in_progress` row with `lease_expires_at < now` to `queued`
(`attempts` already counted), making crashed-worker jobs recoverable on the next tick.

### 8.6 Idempotency invariants

- **One open job per listing** (§5.2). Re-running discovery `INSERT … ON CONFLICT DO NOTHING`
  against the partial index, so a listing with an open job is not duplicated.
- **Snapshot/normalizer dedup** is unchanged: `_link_latest_and_normalizer` enqueues a
  `normalizer_job` only when the content hash differs from `latest_content_hash`.
- **Double-dispatch safe:** a job dispatched twice is leased once; the second `scrape_listing`
  finds it not-`queued`/not-owned and no-ops.

## 9. Pipeline Contracts

### 9.1 Producer — `DiscoveryRunService`

`run_for_portal(portal, mode)`:

1. Open a discovery `IngestionRun` (`status=running`).
2. `DiscoveryService.run_full/run_incremental(portal)` → `listings` (**no scrape loop**).
3. Upsert `source_listing_refs` (reusing `_upsert_listing_ref`).
4. Build the enqueue set (D8: full = all active discovered; incremental = new-only).
5. For each listing:
   - **remote:** `input_ref =` resolved detail URL (`detail_url_template.format(external_id)`,
     falling back to the discovered `listing_url` when the portal has no template); `kind='remote'`.
   - **feed_split:** isolate the listing's raw payload from the fetched feed (shared selector,
     §9.4), `spool.put_part(key, bytes)`, `input_ref = key`, `kind='spool'`,
     `source_page_url = feed_url`. Write the part **only when the job row is newly inserted**
     (avoid orphaning a part when `ON CONFLICT` skips an existing open job).
6. `INSERT scrape_jobs(queued, …) ON CONFLICT DO NOTHING`. Commit. Mark run `completed` with
   `listings_discovered` + `listings_enqueued`.

Discovery's own pagination fetches go through `PolicyHttpClient` (portal hits, paced per-worker).

### 9.2 Dispatcher — `ScrapeDispatchService` (`dispatch_due_scrape_jobs`)

Per beat tick:

1. **Reclaim:** `UPDATE scrape_jobs SET status='queued', lease_expires_at=NULL, locked_by=NULL
   WHERE status='in_progress' AND lease_expires_at < :now`.
2. **Spool jobs (ungated):** select up to `scrape_dispatch_batch_size` eligible
   `kind='spool'` jobs (`status='queued' AND available_at ≤ now`) `FOR UPDATE SKIP LOCKED`,
   lease, `delay(job_id)`.
3. **Remote jobs (gated), per enabled portal:**
   - `in_flight = COUNT(* ) WHERE portal AND kind='remote' AND status='in_progress'`.
   - rpm gate: skip if `now < portal.next_remote_release_at`.
   - `slots = max(0, rate_limit.concurrency − in_flight)`.
   - Select up to `slots` eligible remote jobs `ORDER BY scheduled_at FOR UPDATE SKIP LOCKED`,
     lease each, and `delay(job_id)`. Let `k` be the number released this tick; set
     `portal.next_remote_release_at = now + k × 60/rate_limit.requests_per_minute` so the
     average release rate stays at/under rpm across ticks.

The claim/lease select is abstracted behind a repo method: Postgres emits `FOR UPDATE SKIP
LOCKED`; SQLite (tests) uses a guarded `UPDATE … WHERE status='queued'` with a rowcount check
(§13).

### 9.3 Consumer — `ScrapeWorkerService.run_one(scrape_job_id)` (`scrape_listing`)

1. Load the row; if not `in_progress`, lease-expired, or already terminal → no-op (idempotent).
2. Confirm/extend the lease (`locked_by = worker_id`).
3. **Load bytes** by `kind`:
   - `remote`: `PolicyHttpClient.get(input_ref)` (rate-limited portal hit).
   - `spool`: `spool.open_part(input_ref)` (no portal hit); register the part for cleanup.
4. **Map fields** → `RawScrapeResult`, taking `canonical_url`/`listing_url`/`source_page_url`
   from the `source_listing_ref` (+ job provenance), **never** the spool key (D11).
5. Hash-compare vs `listing.latest_content_hash`:
   - changed → `RawArtifactStore.put` + `_record_snapshot(scrape_job_uid=<this job>)` +
     `_link_latest_and_normalizer` (enqueues the `normalizer_job`).
   - unchanged → bump `last_checked_at` only.
6. **Finalize** per §8.2 and run spool cleanup per §8.5/§8.2.

This subsumes the old `rescrape_listing`: a manual rescrape enqueues a one-off `scrape_job` and
lets the normal consumer path run.

### 9.4 Driver refactor (`remote` vs `feed_split` seam)

Split each driver's responsibilities so both processes can share logic:

- **`select_listing_payload(feed_bytes, detail_select, external_id) -> bytes`** — used by the
  producer's feed_split splitter (§9.1).
- **`map_fields(payload_bytes, portal) -> RawScrapeResult`** — used by the consumer (§9.3).
- The existing combined `scrape(job, portal)` becomes a thin composition of *load → (select) →
  map*, so the in-process `IngestionPipeline` (demos/tests) is preserved unchanged in behavior.

## 10. Celery Task Surface & Queues

| Task | Queue | Change |
|---|---|---|
| `dispatch_due_portal_scans` | ingestion | kept; now dispatches **discovery** tasks |
| `run_portal_full_discovery` / `run_portal_incremental_discovery` | ingestion | **renamed** from `run_portal_full_scan` / `_incremental_scan`; discovery + enqueue only |
| `dispatch_due_scrape_jobs` | ingestion | **new** beat task — the scrape dispatcher (§9.2) |
| `scrape_listing(scrape_job_id)` | **scraping** | **new** consumer (§9.3) |
| `rescrape_listing` | — | **removed**; folded into `scrape_listing` |

`celery_app.py`: add the `scraping` queue to `task_routes`; add a beat entry for
`dispatch_due_scrape_jobs` at `settings.scrape_dispatch_interval_seconds` (default 10s).

## 11. Module Restructure

`apps/api/app/services/ingestion/` (today: a 603-line `service.py`) splits into focused units:

| File | Responsibility |
|---|---|
| `persistence.py` | shared helpers: `_upsert_portal`, `_upsert_listing_ref*`, `_record_snapshot`, `_link_latest_and_normalizer` |
| `discovery_run.py` | `DiscoveryRunService` (producer, §9.1) + `find_due_portal_ids` |
| `dispatch.py` | `ScrapeDispatchService` (§9.2) + the claim/lease repo method |
| `scrape_worker.py` | `ScrapeWorkerService` (consumer, §9.3) |
| `factories.py` | `build_discovery_service` / `build_dispatch_service` / `build_scrape_worker` (+ spool store wiring) |

The monolithic `IngestionService._run` / `_persist_run_results` is removed.

## 12. Demo Script & Make Targets

`make ingest-demo` stays **Redis-free** (LL-003) and exercises the decoupled flow in-process:

1. Clear the filesystem spool root.
2. Run `DiscoveryRunService` for each demo portal → produces `scrape_jobs` (and feed_split
   spool parts as local files).
3. **Drain `scrape_jobs` one-by-one synchronously** via `ScrapeWorkerService.run_one` (no
   Celery `.delay`), which produces `normalizer_jobs` and deletes spool parts.
4. Hand off to the existing normalize demo, which drains `normalizer_jobs`.

`config/portals.example.yml` gains `scraping.input` per portal. No new make targets required.

## 13. Testing Strategy

Unit tests use SQLite in-memory (existing conftest). Per AGENTS.md, LLMs are never called and
queue/retry changes get regression tests.

- **Claim portability (LL-004):** the claim repo method emits `FOR UPDATE SKIP LOCKED` on
  Postgres — pinned by a `postgresql.dialect()` compile assertion — and a guarded
  `UPDATE … WHERE status='queued'` with a rowcount check on SQLite. SKIP-LOCKED concurrency
  itself is asserted at the SQL level, not behaviorally on SQLite.
- **Producer:** enqueues exactly one open job per listing; re-run is idempotent (ON CONFLICT);
  full vs incremental enqueue sets; feed_split writes a spool part per new listing and no part
  on conflict.
- **Consumer:** completed / retry-with-backoff / terminal-failed transitions; dead-letter at
  `max_attempts`; `404 → inactive`; spool part deleted on terminal, kept on retry; recorded
  source is the remote URL, not the spool key.
- **Dispatcher:** lease reclaim of expired `in_progress`; per-portal concurrency cap; rpm gate
  via `next_remote_release_at`; spool jobs ungated.
- **feed_split:** `select_listing_payload` isolates the correct record for JSON (`detail_select`)
  and RSS; consumer maps it identically to a remote fetch.
- **Driver refactor:** `scrape()` composition still produces byte-identical results for the
  existing `pipeline` fixtures (ashby/lever).

## 14. Documentation & Config Deliverables

Per AGENTS.md "Documentation requirements":

1. `docs/components/ingestion/README.md` — decoupled architecture, scrape_jobs lifecycle,
   `scraping.input`, spool store, dispatcher/rate-limit model.
2. `config/portals-yml-reference.md` and `config/portals.example.yml` — the `scraping.input`
   field and per-portal mapping.
3. `.env-example` — `SCRAPE_SPOOL_BUCKET`, `SCRAPE_SPOOL_PREFIX`, `SCRAPE_SPOOL_TTL_SECONDS`,
   `SCRAPE_DISPATCH_INTERVAL_SECONDS`, `SCRAPE_JOB_MAX_ATTEMPTS`, `SCRAPE_LEASE_SECONDS`,
   `SCRAPE_RETRY_BACKOFF_BASE_SECONDS`, `SCRAPE_DISPATCH_BATCH_SIZE`.
4. `docker-compose.*.yml` — a `scraping` Celery worker service; ensure the `ingest-spool`
   MinIO bucket is created (mc) with a TTL lifecycle rule.
5. `docs/database-schema.{md,mmd}` — the `scrape_jobs` / `ingestion_portals` / `ingestion_runs`
   column additions.

## 15. Deferred Work Register

- Freshness / rescrape scheduling (skip recently-scraped listings on full scans).
- Job priority lanes.
- Multi-host scraper scale-out with globally-coordinated rpm beyond the `next_remote_release_at`
  gate.
- Dead-letter inspection/replay UI.
- Spool part compression / batching for very large feeds.

## 16. Risks & Open Questions

- **rpm precision under concurrency > 1.** `next_remote_release_at` spaces *releases*; with
  `concurrency > 1` and slow responses, the instantaneous rate is bounded by concurrency, not
  strictly by rpm. The example portals use `concurrency: 1`, where the gate is exact. Acceptable
  for M7; true token-bucket coordination is deferred (§15).
- **Spool growth.** Mitigated by explicit delete + bucket TTL; a misconfigured TTL could retain
  orphans. The TTL default is documented in `.env-example`.
- **Driver refactor blast radius.** Splitting load/select/map touches `json_api`, `rss_feed`,
  and `html` drivers; the pipeline fixtures (§13) guard against behavior drift.
- **Long scrapes vs lease.** A scrape exceeding `scrape_lease_seconds` could be reclaimed and
  double-run; the worker extends its lease, and snapshot/normalizer writes are hash-idempotent.

## 17. Implementation Sequence (preview)

1. Migration: `scrape_jobs` columns + indexes, `ingestion_portals.next_remote_release_at`,
   `ingestion_runs.listings_enqueued`.
2. `SpoolStore` protocol + filesystem & S3 backends (+ `delete_object`); settings + `.env`.
3. `ScrapingConfig.input` field + validation + example/reference config.
4. Driver refactor: `select_listing_payload` / `map_fields` / composed `scrape`.
5. `persistence.py` extraction from `service.py`.
6. `DiscoveryRunService` (producer) + discovery Celery tasks (rename) + tests.
7. `ScrapeWorkerService` (consumer) + `scrape_listing` task + cleanup + tests.
8. `ScrapeDispatchService` + `dispatch_due_scrape_jobs` beat + claim repo method + tests.
9. `celery_app.py` routes/beat; `docker-compose` scraping worker + spool bucket.
10. Redis-free demo rewrite (§12); docs (§14).

## 18. Definition of Done

- Discovery produces `scrape_jobs` and performs no detail scraping; consumers drain them one at
  a time, write snapshots, and enqueue normalizer jobs only on content change.
- A killed scraper mid-run leaves recoverable Postgres state; the dispatcher reclaims the lease
  and the job completes after restart.
- Per-portal concurrency and rpm are enforced from Postgres, independent of discovery; spool
  reads are ungated.
- `feed_split` portals fetch the portal once; per-listing parts are spooled, consumed, and
  cleaned; recorded source is the remote URL.
- Tests (incl. the SQLite/Postgres claim-portability assertion) and lint pass; the migration is
  included; `make ingest-demo` runs Redis-free end-to-end.
- README, `.env-example`, portals reference, compose, and schema docs are updated.

## Related

- `docs/components/ingestion/README.md` — current ingestion architecture.
- `docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md` — downstream
  `normalizer_jobs` consumer.
- AGENTS.md lessons LL-003 (Redis-free demo), LL-004 (SQLite vs Postgres SQL assertions),
  LL-005 (`source_page_url` / `detail_select`).
