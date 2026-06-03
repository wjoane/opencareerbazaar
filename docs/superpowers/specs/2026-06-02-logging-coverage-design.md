# Logging Coverage — Design Spec

**Date:** 2026-06-02  
**Scope:** Add targeted operational logging to uninstrumented Python service and domain-package code.  
**Approach:** Option A — log at decision/transition points only; aggregate summaries over inner loops.

---

## Problem

The shared logging facade (`jobfitengine_shared.logging.get_logger`) is already wired in Celery workers and a handful of package modules, but the entire service layer in `apps/api/app/services/` has no logging at all, and several domain-package pipeline files are dark. Operators cannot observe run lifecycles, queue decisions, error classification, or cluster assignment without attaching a debugger.

---

## Logging conventions (reminder)

- Facade: `from jobfitengine_shared.logging import get_logger`
- Logger per unit: `log = get_logger(component, domain)` where `domain` is the portal ID for ingestion and `"general"` everywhere else.
- Levels used: `trace`, `debug`, `info`, `warn`, `error`, `fatal`.
- Message is a short static string; variable data goes in keyword args.
- Pass exceptions with `exc=`; never interpolate tracebacks into the message.
- Never log secrets, tokens, raw resumes, or PII.

---

## Files and events

### `apps/api/app/services/ingestion/discovery_run.py`

Module-level logger: `get_logger("ingestion", "general")`.  
Inside `run_for_portal`, a per-portal logger `get_logger("ingestion", portal.id)` is used for events that carry a portal context.

| Location | Event | Level | Key context |
|---|---|---|---|
| `run_for_portal` — before discovery | run started | `info` | `portal_id`, `mode`, `run_id` |
| `run_for_portal` — after discovery | listings discovered | `info` | `portal_id`, `mode`, `run_id`, `discovered` |
| `run_for_portal` — after enqueue | run completed | `info` | `portal_id`, `mode`, `run_id`, `discovered`, `enqueued` |
| `run_for_portal` — except clause | run failed | `error` | `portal_id`, `mode`, `run_id`, `exc` |
| `_enqueue` — open_refs skip | job skipped (open job exists) | `debug` | `external_id` |
| `_enqueue` — spool write | spool part written | `debug` | `key` |
| `_enqueue` — savepoint rollback (concurrent collision) | job skipped (concurrent enqueue) | `debug` | `external_id` |
| `_enqueue` — commit failure cleanup | spool cleanup on commit failure | `warn` | `keys_count` |

### `apps/api/app/services/ingestion/scrape_worker.py`

Module-level logger: `get_logger("ingestion", "general")`.  
`run_one` and finalization helpers use `get_logger("ingestion", portal.id)` when the portal ID is available.

| Location | Event | Level | Key context |
|---|---|---|---|
| `run_one` — rowcount == 0 | claim skipped (already claimed or expired) | `debug` | `scrape_job_id` |
| `run_one` — after claim | scrape started | `debug` | `scrape_job_id`, `kind`, `portal_id`, `external_id`, `attempt` |
| `_finalize_success` — content unchanged | content unchanged, skipping snapshot | `debug` | `scrape_job_id`, `external_id` |
| `_finalize_success` — new snapshot | new snapshot stored, dedup enqueued | `info` | `scrape_job_id`, `external_id`, `storage_key` |
| `_finalize_failure` — retry | job requeued with backoff | `warn` | `scrape_job_id`, `external_id`, `attempt`, `error` |
| `_finalize_failure` — permanent fail | job permanently failed | `error` | `scrape_job_id`, `external_id`, `attempt`, `error` |
| `_finalize_failure` — listing inactive | listing marked inactive (gone) | `warn` | `scrape_job_id`, `external_id` |
| `_finalize_failure` — stale lease skip | finalization skipped (lease reclaimed) | `debug` | `scrape_job_id` |

### `apps/api/app/services/ingestion/dispatch.py`

Module-level logger: `get_logger("ingestion", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `_reclaim_expired` | leases reclaimed | `info` | `reclaimed` (count; 0 suppressed with `debug`) |
| `_dispatch_spool` | spool batch dispatched | `debug` | `dispatched` |
| `_dispatch_remote` — rate-limited | portal skipped (rate-limited) | `debug` | `portal_id` |
| `_dispatch_remote` — concurrency full | portal skipped (concurrency full) | `debug` | `portal_id`, `in_flight` |
| `_dispatch_remote` — dispatched | remote batch dispatched | `info` (if > 0) | `portal_id`, `dispatched` |

### `apps/api/app/services/ingestion/scheduler.py`

Module-level logger: `get_logger("ingestion", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `_check_portal` — running | portal skipped (run in progress) | `debug` | `portal_id` |
| `_check_portal` — no full run yet | portal due (full scan, first time) | `info` | `portal_id` |
| `_check_portal` — incremental due | portal due (incremental) | `info` | `portal_id`, `elapsed_minutes` |
| `_check_portal` — not yet due | portal not yet due | `debug` | `portal_id`, `remaining_minutes` |

### `apps/api/app/services/normalization/service.py`

Module-level logger: `get_logger("normalization", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `persist` — duplicate skip (no reset) | normalization skipped (duplicate) | `debug` | `portal_id`, `external_id`, `content_hash` |
| `persist` — failed dedup reset | failed dedup job reset to pending | `info` | `portal_id`, `external_id`, `version_id` |
| `persist` — new version | job version persisted | `info` | `portal_id`, `external_id`, `version_id`, `normalization_status` |

### `apps/api/app/services/deduplication/service.py`

Module-level logger: `get_logger("deduplication", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `deduplicate_version` — already DONE | dedup skipped (already done) | `debug` | `version_id` |
| `deduplicate_version` — normalization incomplete | dedup skipped (normalization not completed) | `debug` | `version_id`, `normalization_status` |
| `deduplicate_version` — cluster created | new cluster created | `info` | `version_id`, `cluster_id`, `reason` |
| `deduplicate_version` — cluster matched | job assigned to existing cluster | `info` | `version_id`, `cluster_id`, `reason` |
| `_refresh_snapshot` | cluster snapshot refreshed | `debug` | `cluster_id`, `member_count` |

### `apps/api/app/workers/ingestion_tasks.py` (gap-fill)

| Location | Event | Level | Key context |
|---|---|---|---|
| `run_portal_full_discovery` — after run | discovery complete | `info` | `portal_id`, `run_id`, `discovered`, `enqueued` |
| `run_portal_incremental_discovery` — after run | discovery complete | `info` | `portal_id`, `run_id`, `discovered`, `enqueued` |
| `scrape_listing` — portal_id is None | job skipped (portal not found) | `warn` | `scrape_job_id` |

### `packages/ingestion/src/.../discovery/service.py`

Module-level logger: `get_logger("ingestion", "general")`.  
`_run_http` and `_run_browser` use `get_logger("ingestion", portal.id)`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `_run` — entry | discovery run started | `debug` | `portal_id`, `mode`, `run_id` |
| `_run_http` — per page (HTTP error) | page fetch failed | `warn` | `portal_id`, `url`, `status_code` |
| `_run_http` — per page (after absorb) | page fetched | `debug` | `portal_id`, `url`, `new_count` |
| `_run_http` — return | discovery run complete | `info` | `portal_id`, `mode`, `listings`, `pages` |
| `_run_browser` — return | discovery run complete (browser) | `info` | `portal_id`, `mode`, `listings` |

### `packages/ingestion/src/.../pipeline.py`

Existing logger already logs per-scrape failures. Add:

| Location | Event | Level | Key context |
|---|---|---|---|
| `_run` — entry | pipeline run started | `debug` | `portal_id`, `mode` |
| `_run` — return | pipeline run complete | `info` | `portal_id`, `mode`, `discovered`, `scraped`, `unchanged`, `failures` |

### `packages/normalization/src/.../pipeline.py`

Module-level logger: `get_logger("normalization", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `run` — return (completed) | normalization complete | `info` | `portal_id`, `external_id`, `fields_ok`, `fields_failed`, `status` |
| `run` — return (partial/failed) | normalization partial or failed | `warn` | `portal_id`, `external_id`, `fields_failed`, `failed_fields` (list), `status` |
| `_try_strategies` — per field | field extraction attempt | `trace` | `field`, `strategy`, `outcome` (`ok`/`miss`/`blank`/`error`) |

### `packages/normalization/src/.../extractors/enum_fuzzy.py`

Module-level logger: `get_logger("normalization", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `EnumFuzzyMatcher.match` — exact hit | enum exact match | `trace` | `input`, `canonical` |
| `EnumFuzzyMatcher.match` — fuzzy hit | enum fuzzy match | `trace` | `input`, `canonical`, `distance` |
| `EnumFuzzyMatcher.match` — no match | enum match failed | `trace` | `input` |

### `apps/api/app/services/deduplication/matchers.py`

Module-level logger: `get_logger("deduplication", "general")`.  
`TieredMatcher` is the core matching algorithm. Although it lives in `apps/api`, it contains the deduplication decision logic and is included here for algorithm-level traceability.

| Location | Event | Level | Key context |
|---|---|---|---|
| `find_or_create` — per tier, no candidates | tier produced no candidates | `debug` | `version_id`, `tier` |
| `find_or_create` — per tier, revalidation emptied | tier candidates voided after lock | `debug` | `version_id`, `tier`, `candidates_before`, `candidates_after` |
| `find_or_create` — tier match | cluster matched via tier | `debug` | `version_id`, `tier`, `cluster_id`, `candidate_count` |
| `find_or_create` — singleton | no tier matched; singleton created | `debug` | `version_id`, `cluster_id` |

### `packages/deduplication/src/.../merge/recency_fill.py`

Module-level logger: `get_logger("deduplication", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `merge` — entry | merge started | `debug` | `member_count`, `match_reason` |
| `merge` — return | merge complete | `debug` | `member_count`, `skills_count`, `locations_count`, `languages_count` |

---

### `packages/normalization/src/.../transformers/string_cleanup.py`

Module-level logger: `get_logger("normalization", "general")`.  
Log only when the cleaned value differs from the input; truncate both sides to 120 chars at `trace` to keep logs scannable.

| Location | Event | Level | Key context |
|---|---|---|---|
| `clean_string` — value changed | string cleaned | `trace` | `before` (truncated), `after` (truncated) |

### `packages/normalization/src/.../transformers/url_normalize.py`

Module-level logger: `get_logger("normalization", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `normalize_url` — returns None (invalid) | url rejected | `trace` | `input` |
| `normalize_url` — returns canonical | url normalized | `trace` | `input`, `output` |

### `packages/normalization/src/.../normalizers/date.py`

Module-level logger: `get_logger("normalization", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `normalize_date` — returns None | date parse failed | `trace` | `input` (type + truncated value) |
| `normalize_date` — returns datetime | date parsed | `trace` | `input` (truncated), `output` (ISO string) |

### `packages/normalization/src/.../normalizers/location.py`

Module-level logger: `get_logger("normalization", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `normalize_locations` — return | locations parsed | `trace` | `raw` (truncated), `count`, `result` (list of `country_iso2:city`) |

### `packages/normalization/src/.../normalizers/salary.py`

Module-level logger: `get_logger("normalization", "general")`.

| Location | Event | Level | Key context |
|---|---|---|---|
| `normalize_salary_from_ashby_compensation` — return | ashby salary normalized | `trace` | `min`, `max`, `currency`, `period` |
| `normalize_salary_from_regex` — return | regex salary normalized | `trace` | `raw_min`, `raw_max`, `min`, `max`, `currency`, `period` |

---

## What is NOT touched

- Validators (`format_check.py`, `range_check.py`) — boolean predicates with no transformation to log.
- `fuzzy_title.py` in `packages/deduplication` — thin adapter with no internal branching; the tier that calls it (`FuzzyTitleTier`) logs the outcome in `matchers.py`.
- `packages/ingestion/scrapers/html.py` and `json_api.py` — already have a logger; existing usage is sufficient (HTTP errors raise, caller logs).
- Alembic migrations, model definitions, schema files, test files.
- `apps/api/app/routers/` — thin FastAPI handlers; errors propagate as HTTP exceptions, no operational logging needed here.

---

## Testing

No new tests are required: logging is observable behavior, not functional behavior. Existing tests must continue to pass. If any test mocks or asserts on absence of log output, it should be updated, but no tests in this codebase assert on log absence.

---

## Definition of done

- All files listed above have logging added.
- No new `import logging` or direct `loguru` calls are introduced.
- `make lint` and `make test` pass.
- No secrets, tokens, or raw content are logged.
