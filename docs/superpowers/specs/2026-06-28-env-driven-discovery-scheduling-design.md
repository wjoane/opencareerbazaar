# Env-Driven Discovery Scheduling

**Date:** 2026-06-28
**Branch:** feature/M17-enhance-demo (to be continued on a new milestone branch)
**Status:** Approved for implementation

## Problem

The Celery pipeline has a single discovery tick (`dispatch_due_portal_scans`) driven by per-portal `interval_minutes` values in `portals.yml`. This has three problems:

1. Only 6 of 23 enabled portals have an `incremental:` stage; the rest never get recurring discovery.
2. Full discovery has no recurring cadence — `full.interval_minutes` is read from config but never acted on.
3. All portals carry demo-era caps (`max_listings`, `max_pages`, `stop_when_seen: true` on full stages) that suppress production-scale scraping.

## Goal

Two scheduled discovery cadences, fully configurable via environment variables:

- **Daily full sweep** — re-scrapes all listings on every enabled portal, uncapped.
- **Hourly incremental sweep** — scrapes new listings since the last run, stopping when familiar listings are encountered.

All 23 enabled portals participate in both cadences. Downstream stages (normalization → enhancement → deduplication) are already event-driven via the outbox chain and require no changes.

---

## Section 1 — Settings & Environment Variables

Two new fields in `apps/api/app/core/config.py`:

```python
discovery_full_interval_minutes: int = 1440       # DISCOVERY_FULL_INTERVAL_MINUTES
discovery_incremental_interval_minutes: int = 60   # DISCOVERY_INCREMENTAL_INTERVAL_MINUTES
```

New `.env-example` entries:

```
DISCOVERY_FULL_INTERVAL_MINUTES=1440
DISCOVERY_INCREMENTAL_INTERVAL_MINUTES=60
```

Existing settings (`scrape_dispatch_interval_seconds`, `outbox_drain_interval_seconds`, etc.) are unchanged.

---

## Section 2 — Scheduler Service

**File:** `apps/api/app/services/ingestion/scheduler.py`

### Public API change

```python
# Before
find_due_portal_ids(portals: list[PortalConfig]) -> list[str]

# After
find_due_portal_ids(portals: list[PortalConfig], mode: Literal["full", "incremental"]) -> list[str]
```

### Interval source

The interval is no longer read from `portal.discovery.incremental.interval_minutes`. It comes from settings:

- `mode="full"` → `settings.discovery_full_interval_minutes`
- `mode="incremental"` → `settings.discovery_incremental_interval_minutes`

Per-portal `interval_minutes` values in `portals.yml` become vestigial (not removed from the Pydantic model in this change).

### Last-run query

The existing "last any run" query is replaced with a per-mode query:

- `mode="full"` → most recent `ingestion_runs` row for this portal where `mode = 'full'` and `status = 'completed'`
- `mode="incremental"` → same, with `mode = 'incremental'`

The `ingestion_runs` table already has `portal_id`, `mode`, and `completed_at` columns. No schema migration needed.

### Guards

- `mode="incremental"`: skip portals where `portal.discovery.incremental is None` (defensive; all portals will have incremental stages after the portals.yml change).
- Both modes: skip portals whose last completed run for that mode is within the interval.

---

## Section 3 — Beat Tasks

**File:** `apps/api/app/workers/ingestion_tasks.py`

`dispatch_due_portal_scans` is **removed**. Two new tasks replace it:

```python
@celery_app.task(name="app.workers.ingestion_tasks.dispatch_due_full_scans")
def dispatch_due_full_scans() -> dict:
    """Beat-driven task: dispatch full discovery for all portals that are due."""
    ...

@celery_app.task(name="app.workers.ingestion_tasks.dispatch_due_incremental_scans")
def dispatch_due_incremental_scans() -> dict:
    """Beat-driven task: dispatch incremental discovery for all portals that are due."""
    ...
```

Each task:
1. Loads enabled portals from `portals.yml`
2. Calls `scheduler.find_due_portal_ids(portals, mode=<mode>)`
3. Dispatches `run_portal_full_discovery.delay(portal_id)` or `run_portal_incremental_discovery.delay(portal_id)` for each due portal
4. Returns `{"due": N, "dispatched": N}` for observability

### Task routing

`task_routes` in `celery_app.py`:

- Remove: `"app.workers.ingestion_tasks.dispatch_due_portal_scans": {"queue": "ingestion"}`
- Add: `"app.workers.ingestion_tasks.dispatch_due_full_scans": {"queue": "ingestion"}`
- Add: `"app.workers.ingestion_tasks.dispatch_due_incremental_scans": {"queue": "ingestion"}`

---

## Section 4 — Celery Beat Schedule

**File:** `apps/api/app/workers/celery_app.py`

Remove the `ingestion-dispatch-due-portal-scans` entry. Add:

```python
"ingestion-dispatch-due-full-scans": {
    "task": "app.workers.ingestion_tasks.dispatch_due_full_scans",
    "schedule": settings.discovery_full_interval_minutes * 60,
},
"ingestion-dispatch-due-incremental-scans": {
    "task": "app.workers.ingestion_tasks.dispatch_due_incremental_scans",
    "schedule": settings.discovery_incremental_interval_minutes * 60,
},
```

Both use fixed-interval scheduling (`schedule=<seconds>`), not crontab. This keeps cadence configuration entirely in env vars and avoids wall-clock anchoring.

The `celerybeat-schedule` persistence file should be deleted on deployment when this change lands to avoid stale schedule state.

---

## Section 5 — `portals.yml` Changes

### Cap removal (all portals)

For every portal's `full:` stage:

- Remove `max_listings: <N>` (unlimited by default)
- Remove `pagination.max_pages: <N>` where it was a demo cap. For portals where max_pages is the only termination guard (no `stop_when_seen`), set it to `50` rather than removing it entirely.
- Change `stop_when_seen: true` → `stop_when_seen: false` on all `full:` stages. The `DiscoveryStage` default is `True`, which is wrong for full sweeps — a recurring full run must re-scrape listings it has already seen. This is a pre-existing bug that this change fixes.

For existing `incremental:` stages: remove `max_listings` cap if present. Keep `stop_when_seen: true`.

### Add incremental stages to all 17 portals that lack one

For each portal without an `incremental:` stage, add:

```yaml
incremental:
  start_urls: <same as full stage>
  stop_when_seen: true
  pagination:
    max_pages: 3
```

`stop_when_seen: true` is the termination strategy — stop when a listing already in the DB is encountered. `max_pages: 3` is a ceiling to prevent runaway pagination if `stop_when_seen` never triggers (e.g., site restructures all URLs).

No `max_listings` on incremental stages.

---

## Section 6 — Tests

### Scheduler unit tests

**File:** `apps/api/tests/services/ingestion/test_scheduler.py`

- `find_due_portal_ids(..., mode="full")` returns portal with no prior full run
- `find_due_portal_ids(..., mode="full")` skips portal whose last full run is within interval
- `find_due_portal_ids(..., mode="incremental")` skips portal with no `incremental` stage
- `find_due_portal_ids(..., mode="incremental")` returns portal whose last incremental run is overdue
- Both modes skip portals within interval

All unit tests use a fake DB session — no Docker required.

### Beat task unit tests

**File:** `apps/api/tests/workers/test_ingestion_tasks.py`

- `dispatch_due_full_scans` calls `run_portal_full_discovery.delay` for each due portal and returns correct count dict
- `dispatch_due_incremental_scans` calls `run_portal_incremental_discovery.delay` for each due portal
- Neither task dispatches portals the scheduler marks as not due

Both tested with mocked scheduler and mocked Celery `.delay`.

### Removal regression test

Verify `dispatch_due_portal_scans` no longer exists in `ingestion_tasks` to prevent accidental re-introduction.

### portals.yml validation test

Verify all enabled portals have both `full:` and `incremental:` stages after this change. Add this assertion if not already present.

---

## Out of scope

- Per-portal schedule overrides (all portals share the global intervals)
- Crontab-based scheduling (fixed interval is sufficient)
- New beat cadences for normalization/enhancement/deduplication (already event-driven via outbox chain; `OUTBOX_DRAIN_INTERVAL_SECONDS` is the existing env knob for recovery)
- Removing `interval_minutes` from the `DiscoveryStage` Pydantic model (separate cleanup task)
