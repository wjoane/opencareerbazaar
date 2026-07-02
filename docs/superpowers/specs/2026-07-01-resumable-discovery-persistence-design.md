# Resumable Per-Page Discovery Persistence

**Date:** 2026-07-01
**Branch:** feature/M19-resumable-discovery-persistence
**Status:** Approved for implementation

## Problem

`DiscoveryRunService.run_for_portal` (via `DiscoveryService.run_full`/`run_incremental`) walks a portal's entire board in memory before writing anything to Postgres. `_discover_one` calls `discovery.run_full(portal)`, which loops through every page of an (intentionally) unbounded full sweep, accumulating all discovered listings in a Python list, and only after the *entire* walk completes does `_enqueue()` upsert `source_listing_refs` and insert `ScrapeJob` rows — in one commit, at the very end.

This has two consequences, surfaced by a real full scan of `eu-remote-jobs` (425 pages / 8,495 listings, rate-limited to 120 req/min):

1. **No durability.** If the process is killed or crashes at any point during the walk — as happened during that scan — every listing discovered so far is lost. The `ingestion_runs` row is left `status="running"` forever, with `listings_discovered=0`, `listings_enqueued=0`, and nothing in `source_listing_refs`/`scrape_jobs`, regardless of how much real work was done.
2. **No progress visibility.** There's no way to observe an in-flight full scan's progress from the database; the row doesn't change until the whole thing finishes.

## Goal

Persist each page's discovered listings (upsert refs + enqueue scrape jobs) immediately as that page is fetched, rather than batching the entire run in memory. If a run is killed partway through, a later invocation for the same portal + mode resumes from the last successfully persisted page instead of restarting from page 1.

This applies to both `full` and `incremental` modes (they share the same walk loop) and to all discovery paths: HTTP-based (JSON/HTML/RSS boards) and browser-driven (Playwright).

---

## Section 1 — Data model

**File:** new Alembic migration + `apps/api/app/models/ingestion.py`

Add one nullable column to `ingestion_runs`. `IngestionRun` already has one untyped-JSON column with this same "opaque blob, never queried by key" shape — `listings_discovered`'s sibling `source_trace` on `SourceListingRef` — so `resume_state` follows that plain-`JSON` precedent instead of the cross-dialect JSONB pattern used in `canonical.py`/`cluster.py` (which backs columns that materialized views and lookups query by key):

```python
from sqlalchemy import JSON

resume_state: Mapped[Any | None] = mapped_column(JSON, nullable=True)
```

`NULL` means "no interruption in progress." Only rows with `status="running"` are ever read for resume, and `resume_state` is cleared back to `NULL` when a run completes, so a completed run never carries a stale cursor. Shape is path-specific while a run is in progress:

- HTTP path: `{"start_url_index": int, "next_url": str, "page_index": int}` — the next page to fetch, plus the pagination-strategy page counter needed to resume it correctly. `page_index` is required, not cosmetic: `PageParamStrategy.next_url()` computes the *following* page from `start_page + page_index * step`, so jumping straight to `next_url` without also restoring `page_index` makes the strategy recompute the same URL it just resumed from (`page_index` would otherwise reset to `0` on every call), tripping the same-URL loop guard and silently truncating the walk to one page.
- Browser path: `{"start_url_index": int, "page_index": int}` — how many pages to replay (re-navigate/re-click, no persistence) before real work resumes, since a killed browser session has no stable mid-crawl URL to jump back to.
- ATS template portals (`portal.ats is not None`, e.g. the Greenhouse/Lever/Ashby templates) add one more key, `"ats_slug_index": int`, alongside whichever of the above two shapes applies to the underlying board type — see Section 3.

A single JSON column is used instead of several narrow nullable columns (`resume_next_url`, `resume_page_index`, ...) since these shapes are never populated at the same time.

---

## Section 2 — `DiscoveryService` (packages/ingestion)

**File:** `packages/ingestion/src/jobfitengine_ingestion/discovery/service.py`

### Public API change (additive)

```python
OnPageCallback = Callable[[list[DiscoveredListing], dict], None]

def run_full(self, portal: PortalConfig, *, on_page: OnPageCallback | None = None,
             resume_state: dict | None = None) -> DiscoveryRun: ...

def run_incremental(self, portal: PortalConfig, *, seen_external_ids: set[str] | None = None,
                     on_page: OnPageCallback | None = None,
                     resume_state: dict | None = None) -> DiscoveryRun: ...
```

`on_page` is invoked once per successfully-absorbed page with `(new_listings_for_this_page, resume_state_after_this_page)`. `DiscoveryRun.listings`/`fetched_urls` (the full-run accumulation) are unchanged — existing callers/tests that don't pass `on_page` see no behavior change.

### HTTP walk (`_walk_start_url`)

- Accepts a starting `start_url_index` and `next_url` (from `resume_state`) instead of always starting at `stage.start_urls[0]` / the raw `start_url`.
- Computes `next_url` *before* invoking `on_page`, so the persisted cursor always means "safe to fetch next" — never "re-fetch what was just committed."

### Browser walk (`_walk_start_url_browser`)

- Accepts a starting `start_url_index` and `page_index` (from `resume_state`).
- **Fast-forward phase:** for `page_index` pages, calls `_advance_browser_page` to navigate/click forward *without* calling `_absorb_listings` or `on_page`, and without evaluating any stop condition — these pages were already fully processed in a prior attempt, so pagination is known to have continued past them.
- After fast-forwarding, falls into the existing walk loop unchanged, now invoking `on_page` per page as usual.

---

## Section 3 — `DiscoveryRunService` (apps/api)

**File:** `apps/api/app/services/ingestion/discovery_run.py`

### Resume detection

At the start of `run_for_portal`, query for the most recently started `IngestionRun` (by `started_at`) with `status="running"` for this `(portal_uid, mode)`:

- Found → reuse its `run_id`; read `resume_state` to pass into `DiscoveryService`.
- Not found → create a fresh `IngestionRun` row as today (`resume_state=None`).

### Per-page persistence callback

`_discover_one` passes an `on_page` callback into `DiscoveryService` that replaces today's single post-hoc `_enqueue()` call. For each page, in one DB session/commit:

1. Upsert `source_listing_refs` + insert `ScrapeJob` rows for that page's listings (today's `_enqueue` body, now called once per page instead of once per run). The insert count (some listings are skipped when an open job already exists for that ref — unchanged existing behavior) is the page's `enqueued` delta; the count of listings passed in is the page's `discovered` delta. These are not always equal.
2. Increment `IngestionRun.listings_discovered` by the page's `discovered` delta and `listings_enqueued` by its `enqueued` delta.
3. Overwrite `IngestionRun.resume_state` with the new cursor.

A kill between any two pages leaves every prior page's work durably committed and the run resumable from exactly where it stopped.

`run_for_portal`'s final `status="completed"` update also clears `resume_state` back to `NULL`, so a completed row never carries a stale in-progress cursor for ad-hoc inspection.

### ATS template portals (`_discover_ats`)

`_discover_ats` materializes one concrete `PortalConfig` per registered company slug and calls `_discover_one` for each in turn, all under the single `IngestionRun` row created for the template portal. Resume must also account for which slug was in progress, not just the page within it:

- After each slug's `_discover_one` call fully completes, `_discover_ats` writes `resume_state["ats_slug_index"]` (the index of the *next* slug to start) via the same per-page-commit mechanism, clearing the inner `next_url`/`page_index` keys (that slug's walk is done).
- On resume, `_discover_ats` skips slugs before the stored `ats_slug_index` entirely and resumes the stored slug with whatever inner cursor (`next_url`/`page_index`) was captured for it — if the kill happened between slugs (inner cursor absent), that slug simply restarts from its own page 1.
- Slugs after the resumed one proceed as normal, page 1 onward.

---

## Section 4 — Known limitation

No lease/lock prevents two processes from resuming the same dangling `status="running"` row concurrently. This mirrors an existing gap — `dispatch_due_full_scans` doesn't guard against concurrent full scans on a portal either — so it's not new risk, but it is explicitly not solved here. A `ScrapeJob`-style lease (`locked_by`/`lease_expires_at`) would be the natural follow-up if concurrent-run collisions become a real problem.

---

## Section 5 — Tests

### `DiscoveryService` (packages/ingestion)

- `on_page` is invoked once per page with that page's new listings only (not cumulative).
- `on_page`'s resume-state payload matches the page just absorbed (`next_url` for HTTP, `page_index` for browser).
- Passing `resume_state` to `run_full`/`run_incremental` starts the HTTP walk at the given `start_url_index`/`next_url` instead of page 1.
- Browser walk fast-forwards `page_index` pages with no `on_page` calls, then resumes normal per-page callbacks.
- No `on_page` passed → behavior identical to today (regression guard).

### `DiscoveryRunService` (apps/api)

- A portal with no prior run starts fresh (`resume_state=None`, new `run_id`).
- A dangling `status="running"` row for the same `(portal_uid, mode)` is resumed (same `run_id`, cursor passed through).
- Simulated kill mid-run (raise after N pages) leaves prior pages' `source_listing_refs`/`scrape_jobs` committed and `resume_state` set to resume after page N.
- A completed run is never treated as resumable.
- ATS template portal: simulated kill after M of N company slugs complete leaves `resume_state["ats_slug_index"] == M`; resuming skips slugs `0..M-1` and restarts slug `M` from its own page 1.

### Migration

Upgrade/downgrade smoke test for the new `resume_state` column.

---

## Out of scope

- Distributed locking/leasing against concurrent resume of the same dangling run (Section 4).
- Resuming a run if the portal's `discovery` config changed between the original attempt and the resume (e.g., `start_urls` edited). Cursor validity against current config is not checked; a mismatched cursor could skip or mis-target pages. Treated as an operator responsibility for now.
- Changing `dispatch_due_full_scans`/`dispatch_due_incremental_scans` to detect and prioritize resumable dangling runs — they will pick one up naturally next time they dispatch that portal, but no special-casing is added.
