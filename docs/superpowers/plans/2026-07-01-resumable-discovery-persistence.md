# Resumable Per-Page Discovery Persistence Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make discovery runs persist each page's listings as soon as that page is fetched (instead of buffering the whole unbounded walk in memory), and resume from the last committed page if the process is killed mid-run.

**Architecture:** `DiscoveryService` (packages/ingestion) gains an optional `on_page` callback and `resume_state` parameter on `run_full`/`run_incremental`, invoked once per page for both the HTTP walk and the Playwright browser walk. `DiscoveryRunService` (apps/api) supplies that callback: it upserts refs + enqueues `ScrapeJob` rows and persists a resume cursor onto the owning `IngestionRun` row, in one DB commit per page. On the next invocation for the same portal + mode, a dangling `status="running"` row is detected and resumed from its stored cursor instead of restarting from page 1.

**Tech Stack:** Python 3.12, SQLAlchemy 2 / Alembic, pytest, SQLite-in-memory for unit tests.

## Global Constraints

- Spec: `docs/superpowers/specs/2026-07-01-resumable-discovery-persistence-design.md` — every task below implements one of its sections; do not add behavior beyond what it describes.
- `resume_state` is a single nullable JSON column on `ingestion_runs` (not several narrow columns) — shape differs by path (HTTP vs browser vs ATS) and is documented per-task below.
- Only `IngestionRun` rows with `status="running"` are ever read for resume; a `"failed"` or `"completed"` row is never auto-resumed.
- No distributed locking against two processes resuming the same dangling row concurrently — explicitly out of scope (spec Section 4).
- `DiscoveryService.run_full`/`run_incremental` changes must be strictly additive — every existing call site and test that doesn't pass `on_page`/`resume_state` must see zero behavior change.
- Follow this repo's logging facade (`jobfitengine_shared.logging.get_logger`) and existing per-portal logger conventions — do not introduce `logging.getLogger` or new log call shapes.

---

### Task 1: `resume_state` column on `ingestion_runs`

**Files:**
- Modify: `apps/api/app/models/ingestion.py` (`IngestionRun` class, after `listings_enqueued`)
- Create: `apps/api/alembic/versions/0010_ingestion_run_resume_state.py`
- Modify: `apps/api/tests/test_ingestion_models.py`

**Interfaces:**
- Produces: `IngestionRun.resume_state: dict[str, Any] | None` — read/written by every later task.

- [ ] **Step 1: Write the failing model tests**

Add to `apps/api/tests/test_ingestion_models.py`, right after `test_ingestion_portal_icon_filename_nullable` (currently ending at line 336):

```python
def test_ingestion_run_has_resume_state(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        portal = IngestionPortal(
            portal_id="resume-demo", name="Resume Demo", enabled=True,
            created_at=_utc(), updated_at=_utc(),
        )
        session.add(portal)
        session.flush()
        run = IngestionRun(
            portal_uid=portal.id, mode="full", started_at=_utc(),
            resume_state={"start_url_index": 0, "next_url": "https://example.com/page/2"},
        )
        session.add(run)
        session.flush()
        assert run.resume_state == {"start_url_index": 0, "next_url": "https://example.com/page/2"}


def test_ingestion_run_resume_state_nullable(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        portal = IngestionPortal(
            portal_id="resume-demo-2", name="Resume Demo 2", enabled=True,
            created_at=_utc(), updated_at=_utc(),
        )
        session.add(portal)
        session.flush()
        run = IngestionRun(portal_uid=portal.id, mode="full", started_at=_utc())
        session.add(run)
        session.flush()
        assert run.resume_state is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api pytest tests/test_ingestion_models.py -k resume_state -v`
Expected: FAIL — `TypeError: 'resume_state' is an invalid keyword argument for IngestionRun`

- [ ] **Step 3: Add the column to the model**

In `apps/api/app/models/ingestion.py`, inside `IngestionRun` (after the `listings_enqueued` line):

```python
    listings_enqueued: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resume_state: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
```

`Any` and `JSON` are already imported at the top of this file (used by `SourceListingRef.source_trace`) — no new imports needed.

- [ ] **Step 4: Run tests to verify they pass**

Run: same command as Step 2.
Expected: PASS

- [ ] **Step 5: Write the migration**

Create `apps/api/alembic/versions/0010_ingestion_run_resume_state.py`:

```python
"""add resume_state to ingestion_runs

Revision ID: 0010_ingestion_run_resume_state
Revises: 0009_enhancer_jobs
Create Date: 2026-07-01 12:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_ingestion_run_resume_state"
down_revision: Union[str, None] = "0009_enhancer_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ingestion_runs",
        sa.Column("resume_state", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ingestion_runs", "resume_state")
```

- [ ] **Step 6: Run the existing migration round-trip test**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api pytest tests/test_ingestion_models.py -k test_alembic_migration_round_trip -v`
Expected: PASS (this test upgrades to `head` and downgrades to `base` — it now exercises revision `0010` automatically, no test code changes needed).

- [ ] **Step 7: Apply the migration to the running dev database**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api alembic -c alembic.ini upgrade head`
Expected: output ends with `... -> 0010_ingestion_run_resume_state, add resume_state to ingestion_runs`

- [ ] **Step 8: Run the full ingestion model test file**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api pytest tests/test_ingestion_models.py -v`
Expected: all PASS (no regressions in the rest of the file)

- [ ] **Step 9: Commit**

```bash
git add apps/api/app/models/ingestion.py apps/api/alembic/versions/0010_ingestion_run_resume_state.py apps/api/tests/test_ingestion_models.py
git commit -m "Add resume_state column to ingestion_runs"
```

---

### Task 2: `DiscoveryService` HTTP path — per-page callback + resume

**Files:**
- Modify: `packages/ingestion/src/jobfitengine_ingestion/discovery/service.py`
- Create: `packages/ingestion/tests/test_discovery_resume.py`

**Interfaces:**
- Consumes: nothing new (uses existing `DiscoveryStage`, `PortalConfig`, `DiscoveredListing`, `_absorb_listings`, `_pagination_strategy`, `_max_pages`).
- Produces:
  - `OnPageCallback = Callable[[list[DiscoveredListing], dict[str, Any]], None]`
  - `DiscoveryService.run_full(portal, *, on_page: OnPageCallback | None = None, resume_state: dict[str, Any] | None = None) -> DiscoveryRun`
  - `DiscoveryService.run_incremental(portal, *, seen_external_ids=None, on_page: OnPageCallback | None = None, resume_state: dict[str, Any] | None = None) -> DiscoveryRun`
  - HTTP-path `resume_state` shape: `{"start_url_index": int, "next_url": str | None}`.

- [ ] **Step 1: Write the failing tests**

Create `packages/ingestion/tests/test_discovery_resume.py`:

```python
"""Tests for DiscoveryService's on_page callback and resume_state (HTTP path).

Browser-path callback/resume behavior lives in test_discovery_resume_browser.py.
"""
from __future__ import annotations

from datetime import datetime, timezone

from jobfitengine_ingestion.config import load_portal_config
from jobfitengine_ingestion.discovery.service import DiscoveryService
from jobfitengine_ingestion.http import FakeHttpClient, HttpResponse

_PAGED_YAML = """
version: 1
portals:
  - id: hpaged
    name: HTML paged
    base_url: https://board.example.com
    default_driver: html
    discovery:
      start_urls: ["/"]
      listing_links:
        selector: "a.job-card"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
      pagination:
        strategy: page_param
        url_template: "/page/{page}"
        start_page: 2
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""

_MULTI_START_YAML = """
version: 1
portals:
  - id: hmulti
    name: HTML multi
    base_url: https://board.example.com
    default_driver: html
    discovery:
      start_urls: ["/eng", "/sales"]
      listing_links:
        selector: "a.job-card"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""


def _html_response(url: str, body: str) -> HttpResponse:
    return HttpResponse(
        status_code=200, final_url=url,
        headers={"content-type": "text/html"}, content=body.encode("utf-8"),
    )


def _card(slug: str) -> str:
    return f'<a class="job-card" href="/jobs/{slug}">{slug}</a>'


def _portal(tmp_path, yaml_text: str = _PAGED_YAML):
    path = tmp_path / "p.yml"
    path.write_text(yaml_text, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _http_with_three_pages() -> FakeHttpClient:
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/",
        _html_response("https://board.example.com/", _card("a") + _card("b")),
    )
    http.register(
        "https://board.example.com/page/2",
        _html_response("https://board.example.com/page/2", _card("c")),
    )
    http.register(
        "https://board.example.com/page/3",
        _html_response("https://board.example.com/page/3", "<html><body>nothing</body></html>"),
    )
    return http


def _service(http: FakeHttpClient) -> DiscoveryService:
    return DiscoveryService(http, clock=lambda: datetime(2026, 7, 1, tzinfo=timezone.utc), run_id_factory=lambda: "r")


def test_on_page_is_invoked_once_per_page_with_only_that_pages_listings(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = _http_with_three_pages()
    calls: list[list[str]] = []
    service = _service(http)
    service.run_full(portal, on_page=lambda listings, resume: calls.append([listing.external_id for listing in listings]))
    assert calls == [["a", "b"], ["c"]]


def test_on_page_resume_state_carries_the_next_url(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = _http_with_three_pages()
    resume_states: list[dict] = []
    service = _service(http)
    service.run_full(portal, on_page=lambda listings, resume: resume_states.append(resume))
    assert resume_states[0] == {"start_url_index": 0, "next_url": "https://board.example.com/page/2"}
    # PageParamStrategy is pure — it computes the next templated URL from
    # page_index alone, with no knowledge that page 3 turns out empty. A
    # resume from this cursor will fetch page 3 for real and stop there
    # (one harmless extra request), rather than needing a look-ahead fetch
    # to pre-verify emptiness.
    assert resume_states[1] == {"start_url_index": 0, "next_url": "https://board.example.com/page/3"}


def test_resume_state_starts_the_walk_at_the_given_next_url(tmp_path) -> None:
    """A resume_state pointing at page 3 must not re-fetch pages 1-2."""
    portal = _portal(tmp_path)
    http = _http_with_three_pages()
    service = _service(http)
    result = service.run_full(
        portal, resume_state={"start_url_index": 0, "next_url": "https://board.example.com/page/3"},
    )
    assert result.fetched_urls == ["https://board.example.com/page/3"]
    assert result.listings == []
    assert len(http.calls) == 1


def test_resume_skips_fully_completed_start_urls(tmp_path) -> None:
    portal = _portal(tmp_path, _MULTI_START_YAML)
    http = FakeHttpClient()
    http.register("https://board.example.com/eng", _html_response("https://board.example.com/eng", _card("e1")))
    http.register("https://board.example.com/sales", _html_response("https://board.example.com/sales", _card("s1")))
    service = _service(http)
    result = service.run_full(portal, resume_state={"start_url_index": 1, "next_url": None})
    assert [listing.external_id for listing in result.listings] == ["s1"]
    assert [c[0] for c in http.calls] == ["https://board.example.com/sales"]


def test_no_on_page_passed_behaves_identically_to_today(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = _http_with_three_pages()
    service = _service(http)
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a", "b", "c"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api sh -c 'cd /packages/ingestion && python -m pytest tests/test_discovery_resume.py -v'`
Expected: FAIL — `TypeError: run_full() got an unexpected keyword argument 'on_page'`

- [ ] **Step 3: Add the `OnPageCallback` type and thread it through the HTTP path**

In `packages/ingestion/src/jobfitengine_ingestion/discovery/service.py`, add after the `DiscoveryRun` dataclass (after line 37):

```python
OnPageCallback = Callable[[list[DiscoveredListing], dict[str, Any]], None]
```

Replace `run_full`/`run_incremental` (lines 96-110):

```python
    def run_full(
        self, portal: PortalConfig, *,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        return self._run(
            portal, portal.discovery, mode="full", seen_external_ids=None,
            on_page=on_page, resume_state=resume_state,
        )

    def run_incremental(
        self, portal: PortalConfig, *,
        seen_external_ids: set[str] | None = None,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        return self._run(
            portal, portal.discovery, mode="incremental",
            seen_external_ids=seen_external_ids or set(),
            on_page=on_page, resume_state=resume_state,
        )
```

Replace `_run` (lines 115-136):

```python
    def _run(
        self, portal: PortalConfig, stage: DiscoveryStage, *,
        mode: str, seen_external_ids: set[str] | None,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        run_id = self._run_id_factory()
        started_at = self._clock()
        get_logger("ingestion", portal.id).debug(
            "discovery run started", portal_id=portal.id, mode=mode, run_id=run_id,
        )
        if stage.requires_browser:
            # _run_browser does not accept on_page/resume_state yet — that
            # lands in Task 3, which updates this call site too. Forwarding
            # them here now would raise TypeError on every browser-driven
            # portal, including ones that pass neither argument.
            return self._run_browser(
                portal, stage, mode=mode, seen_external_ids=seen_external_ids,
                run_id=run_id, started_at=started_at,
            )
        return self._run_http(
            portal, stage, mode=mode, seen_external_ids=seen_external_ids,
            run_id=run_id, started_at=started_at,
            on_page=on_page, resume_state=resume_state,
        )
```

Replace `_run_http` (lines 138-166):

```python
    def _run_http(
        self, portal: PortalConfig, stage: DiscoveryStage, *,
        mode: str, seen_external_ids: set[str] | None,
        run_id: str, started_at: datetime,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        state = _RunState(mode=mode, run_id=run_id, seen_external_ids=seen_external_ids)
        strategy = _pagination_strategy(stage)
        max_pages = _max_pages(stage, mode)
        log = get_logger("ingestion", portal.id)

        resume_start_index = resume_state.get("start_url_index", 0) if resume_state else 0
        resume_next_url = resume_state.get("next_url") if resume_state else None

        for index, start_url in enumerate(stage.start_urls):
            if index < resume_start_index:
                continue
            next_url_for_this = resume_next_url if index == resume_start_index else None
            if self._walk_start_url(
                portal, stage, start_url, strategy, max_pages, state, log,
                start_url_index=index, resume_next_url=next_url_for_this, on_page=on_page,
            ):
                break

        log.info("discovery run complete", portal_id=portal.id, mode=mode,
                 listings=len(state.listings), pages=len(state.fetched_urls))
        return DiscoveryRun(
            portal_id=portal.id, mode=mode, run_id=run_id, started_at=started_at,
            listings=state.listings, fetched_urls=state.fetched_urls,
        )
```

Replace `_walk_start_url` (lines 168-224):

```python
    def _walk_start_url(
        self, portal: PortalConfig, stage: DiscoveryStage, start_url: str,
        strategy: Any | None, max_pages: int | None, state: _RunState, log: Any,
        *, start_url_index: int, resume_next_url: str | None,
        on_page: OnPageCallback | None,
    ) -> bool:
        """Paginate one ``start_url``. Returns ``True`` if the run should stop entirely."""

        absolute_start = urljoin(portal.base_url + "/", start_url.lstrip("/"))
        current_url = resume_next_url or absolute_start

        page_index = 0
        while True:
            if max_pages is not None and page_index >= max_pages:
                return False
            state.fetched_urls.append(current_url)
            if current_url in self.fetch_cache:
                response = self.fetch_cache[current_url]
            else:
                response = self._http.get(
                    current_url, headers=self._request_headers(portal)
                )
                self.fetch_cache[current_url] = response

            if response.status_code >= 400:
                log.warn("page fetch failed", portal_id=portal.id,
                         url=current_url, status_code=response.status_code)
                return False

            new_count, stop = self._absorb_listings(
                items_seq=self._iter_listings(portal, stage, response, current_url, state.run_id),
                listings=state.listings,
                emitted=state.emitted_external_ids,
                stage=stage,
                mode=state.mode,
                seen=state.seen_external_ids,
            )
            log.debug("page fetched", portal_id=portal.id,
                      url=current_url, new_count=new_count)

            if strategy is None or new_count == 0 or stop:
                next_url = None
            else:
                next_url = strategy.next_url(
                    start_url=absolute_start, current_url=current_url,
                    response=response, page_index=page_index,
                )
                if next_url == current_url:
                    next_url = None

            if on_page is not None and new_count:
                new_listings = state.listings[-new_count:]
                on_page(new_listings, {"start_url_index": start_url_index, "next_url": next_url})

            if stop:
                return True
            if next_url is None:
                return False
            current_url = next_url
            page_index += 1
```

**Known limitation (do not attempt to fix in this task):** if the process is killed in the narrow window after one `start_url` fully finishes but before the next `start_url`'s first page is absorbed, the persisted cursor still names the just-finished `start_url`, so a resume re-walks it from page 1. Harmless (idempotent, thanks to `_enqueue`'s existing open-job dedup) but wastes some HTTP calls. Only affects portals with more than one `start_urls` entry.

- [ ] **Step 4: Run tests to verify they pass**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api sh -c 'cd /packages/ingestion && python -m pytest tests/test_discovery_resume.py -v'`
Expected: all PASS

- [ ] **Step 5: Run the full existing pagination/discovery test files to confirm no regression**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api sh -c 'cd /packages/ingestion && python -m pytest tests/test_pagination.py tests/test_json_discovery.py tests/test_html_discovery.py tests/test_rss_feed.py tests/test_sitemap_discovery.py tests/test_click_button_discovery.py -v'`
Expected: all PASS, unchanged. `test_click_button_discovery.py` is the browser-driven path — it must keep passing even though this task only touches the HTTP path, because `_run` is shared infrastructure for both; this is the regression check that would have caught `_run` forwarding new keyword arguments to `_run_browser` before `_run_browser` accepts them.

- [ ] **Step 6: Commit**

```bash
git add packages/ingestion/src/jobfitengine_ingestion/discovery/service.py packages/ingestion/tests/test_discovery_resume.py
git commit -m "Add per-page on_page callback and resume_state to DiscoveryService HTTP path"
```

---

**Post-implementation correction (found while reviewing Task 5, applies retroactively to this task's already-committed code — do not skip):** `PageParamStrategy.next_url()` computes the next page as `start_page + page_index * step`. Above, `page_index` always starts at `0` for every call to `_walk_start_url`, including a resumed one — it is never seeded from anything in `resume_state`. So resuming at `resume_next_url` (say, page 2) recomputes "next page" as `start_page + 0*step`, which is page 2 again — the *same* URL just resumed from — tripping the `next_url == current_url -> next_url = None` guard and silently truncating the walk to exactly one page, no matter how many pages actually remain. This defeats HTTP-path resume for any `page_param`-strategy portal (the strategy the motivating `eu-remote-jobs` incident uses) beyond recovering a single page.

The browser path (Task 3) does not have this bug — its fast-forward loop naturally carries `page_index` forward into the main loop rather than resetting it.

Fix: add `page_index` to the HTTP `resume_state` shape (now `{"start_url_index": int, "next_url": str, "page_index": int}` — the spec document has been updated to match) and seed `_walk_start_url`'s `page_index` from it when resuming.

Replace `_run_http` (the version committed by this task):

```python
    def _run_http(
        self, portal: PortalConfig, stage: DiscoveryStage, *,
        mode: str, seen_external_ids: set[str] | None,
        run_id: str, started_at: datetime,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        state = _RunState(mode=mode, run_id=run_id, seen_external_ids=seen_external_ids)
        strategy = _pagination_strategy(stage)
        max_pages = _max_pages(stage, mode)
        log = get_logger("ingestion", portal.id)

        resume_start_index = resume_state.get("start_url_index", 0) if resume_state else 0
        resume_next_url = resume_state.get("next_url") if resume_state else None
        resume_page_index = resume_state.get("page_index", 0) if resume_state else 0

        for index, start_url in enumerate(stage.start_urls):
            if index < resume_start_index:
                continue
            next_url_for_this = resume_next_url if index == resume_start_index else None
            page_index_for_this = resume_page_index if index == resume_start_index else 0
            if self._walk_start_url(
                portal, stage, start_url, strategy, max_pages, state, log,
                start_url_index=index, resume_next_url=next_url_for_this,
                resume_page_index=page_index_for_this, on_page=on_page,
            ):
                break

        log.info("discovery run complete", portal_id=portal.id, mode=mode,
                 listings=len(state.listings), pages=len(state.fetched_urls))
        return DiscoveryRun(
            portal_id=portal.id, mode=mode, run_id=run_id, started_at=started_at,
            listings=state.listings, fetched_urls=state.fetched_urls,
        )
```

Replace `_walk_start_url`:

```python
    def _walk_start_url(
        self, portal: PortalConfig, stage: DiscoveryStage, start_url: str,
        strategy: Any | None, max_pages: int | None, state: _RunState, log: Any,
        *, start_url_index: int, resume_next_url: str | None, resume_page_index: int,
        on_page: OnPageCallback | None,
    ) -> bool:
        """Paginate one ``start_url``. Returns ``True`` if the run should stop entirely."""

        absolute_start = urljoin(portal.base_url + "/", start_url.lstrip("/"))
        current_url = resume_next_url or absolute_start
        # page_index is only meaningful paired with resume_next_url — if
        # there's no next_url to resume to, this start_url begins fresh at
        # absolute_start regardless of any stale page_index value.
        page_index = resume_page_index if resume_next_url else 0

        while True:
            if max_pages is not None and page_index >= max_pages:
                return False
            state.fetched_urls.append(current_url)
            if current_url in self.fetch_cache:
                response = self.fetch_cache[current_url]
            else:
                response = self._http.get(
                    current_url, headers=self._request_headers(portal)
                )
                self.fetch_cache[current_url] = response

            if response.status_code >= 400:
                log.warn("page fetch failed", portal_id=portal.id,
                         url=current_url, status_code=response.status_code)
                return False

            new_count, stop = self._absorb_listings(
                items_seq=self._iter_listings(portal, stage, response, current_url, state.run_id),
                listings=state.listings,
                emitted=state.emitted_external_ids,
                stage=stage,
                mode=state.mode,
                seen=state.seen_external_ids,
            )
            log.debug("page fetched", portal_id=portal.id,
                      url=current_url, new_count=new_count)

            if strategy is None or new_count == 0 or stop:
                next_url = None
            else:
                next_url = strategy.next_url(
                    start_url=absolute_start, current_url=current_url,
                    response=response, page_index=page_index,
                )
                if next_url == current_url:
                    next_url = None

            if on_page is not None and new_count:
                new_listings = state.listings[-new_count:]
                on_page(new_listings, {
                    "start_url_index": start_url_index,
                    "next_url": next_url,
                    "page_index": page_index + 1,
                })

            if stop:
                return True
            if next_url is None:
                return False
            current_url = next_url
            page_index += 1
```

Update `test_discovery_resume.py`:

- `test_on_page_resume_state_carries_the_next_url`: both expected dicts need a `"page_index"` key: `resume_states[0] == {"start_url_index": 0, "next_url": "https://board.example.com/page/2", "page_index": 1}` and `resume_states[1] == {"start_url_index": 0, "next_url": "https://board.example.com/page/3", "page_index": 2}`.
- Add a new test proving the actual bug is fixed — this is the regression test that matters most: resume at page 2 (with the correct `page_index: 1`) against a fixture with 3+ real pages beyond the resume point, and assert the walk continues past page 2 to fetch page 3 (and beyond), rather than stopping after exactly one page. Name it something like `test_resume_continues_pagination_past_the_first_recovered_page`. Use the existing `_http_with_three_pages()` fixture or extend it — the key assertion is that resuming at `{"start_url_index": 0, "next_url": ".../page/2", "page_index": 1}` results in fetching page 2 *and* page 3 (not just page 2), with `result.listings` containing both pages' content.
- `test_resume_state_starts_the_walk_at_the_given_next_url` and `test_resume_skips_fully_completed_start_urls` are unaffected in outcome (both resume with `next_url` values whose page either has zero new listings or whose start_url resumes with no inner cursor at all, so `page_index` is never consulted in either path) — no changes required, though adding `"page_index"` to their input dicts for realism is fine.

---

### Task 3: `DiscoveryService` browser path — per-page callback + fast-forward resume

**Files:**
- Modify: `packages/ingestion/src/jobfitengine_ingestion/discovery/service.py`
- Create: `packages/ingestion/tests/test_discovery_resume_browser.py`

**Interfaces:**
- Consumes: `OnPageCallback` from Task 2.
- Produces: Browser-path `resume_state` shape: `{"start_url_index": int, "page_index": int}` (`page_index` = number of pages already completed, to fast-forward through).

- [ ] **Step 1: Write the failing tests**

Create `packages/ingestion/tests/test_discovery_resume_browser.py`:

```python
"""Tests for DiscoveryService's on_page callback and resume_state (browser path)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from jobfitengine_ingestion.config import load_portal_config
from jobfitengine_ingestion.discovery.service import DiscoveryService
from jobfitengine_ingestion.http import FakeHttpClient, HttpResponse


@dataclass
class _FakeListingPageBrowser:
    """Minimal scripted ListingPageBrowser — see test_click_button_discovery.py
    for the fuller fixture this mirrors."""

    pages: list[tuple[str, str]]
    index: int = 0
    click_calls: int = 0

    def navigate(self, url, *, wait_for_selector=None, wait_until="domcontentloaded", timeout_ms=30_000):
        for i, (page_url, _html) in enumerate(self.pages):
            if page_url == url:
                self.index = i
                break
        return self._current_response()

    def content(self):
        return self._current_response()

    def click_next(self, selector, *, wait_for_selector=None, timeout_ms=30_000):
        self.click_calls += 1
        if self.index + 1 >= len(self.pages):
            return False
        self.index += 1
        return True

    def close(self):
        pass

    def _current_response(self):
        url, html = self.pages[self.index]
        return HttpResponse(status_code=200, final_url=url,
                             headers={"content-type": "text/html"}, content=html.encode("utf-8"))


_SPA_YAML = """
version: 1
portals:
  - id: spa
    name: SPA
    base_url: https://spa.example.com
    default_driver: playwright
    discovery:
      start_urls: ["/board?page=1"]
      listing_links:
        selector: "a.card"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
      browser:
        wait_for_selector: "a.card"
      pagination:
        strategy: click_button
        next_selector: "button.next"
        wait_for_selector: "a.card"
    scraping:
      driver: playwright
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""


def _spa_card(slugs: list[str], page_url: str) -> tuple[str, str]:
    body = "<html><body>" + "".join(f'<a class="card" href="/jobs/{s}">job</a>' for s in slugs) + "</body></html>"
    return page_url, body


def _spa_portal(tmp_path):
    path = tmp_path / "p.yml"
    path.write_text(_SPA_YAML, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _spa_service(browser: _FakeListingPageBrowser) -> DiscoveryService:
    return DiscoveryService(
        FakeHttpClient(), clock=lambda: datetime(2026, 7, 1, tzinfo=timezone.utc),
        run_id_factory=lambda: "r", listing_browser_factory=lambda portal: browser,
    )


def test_browser_on_page_reports_page_index_cursor(tmp_path) -> None:
    portal = _spa_portal(tmp_path)
    browser = _FakeListingPageBrowser(pages=[
        _spa_card(["a1"], "https://spa.example.com/board?page=1"),
        _spa_card(["b1"], "https://spa.example.com/board?page=2"),
    ])
    resume_states: list[dict] = []
    service = _spa_service(browser)
    service.run_full(portal, on_page=lambda listings, resume: resume_states.append(resume))
    assert resume_states == [
        {"start_url_index": 0, "page_index": 1},
        {"start_url_index": 0, "page_index": 2},
    ]


def test_browser_resume_fast_forwards_without_persisting(tmp_path) -> None:
    portal = _spa_portal(tmp_path)
    browser = _FakeListingPageBrowser(pages=[
        _spa_card(["a1"], "https://spa.example.com/board?page=1"),
        _spa_card(["b1"], "https://spa.example.com/board?page=2"),
        _spa_card(["c1"], "https://spa.example.com/board?page=3"),
    ])
    calls: list[list[str]] = []
    service = _spa_service(browser)
    result = service.run_full(
        portal, resume_state={"start_url_index": 0, "page_index": 1},
        on_page=lambda listings, resume: calls.append([listing.external_id for listing in listings]),
    )
    # Page 1 ("a1") was already processed before the kill — fast-forwarded
    # with no callback. Real work resumes at page 2.
    assert calls == [["b1"], ["c1"]]
    assert [listing.external_id for listing in result.listings] == ["b1", "c1"]


def test_no_resume_state_behaves_identically_to_today(tmp_path) -> None:
    portal = _spa_portal(tmp_path)
    browser = _FakeListingPageBrowser(pages=[
        _spa_card(["a1"], "https://spa.example.com/board?page=1"),
        _spa_card(["b1"], "https://spa.example.com/board?page=2"),
    ])
    service = _spa_service(browser)
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a1", "b1"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api sh -c 'cd /packages/ingestion && python -m pytest tests/test_discovery_resume_browser.py -v'`
Expected: FAIL — `run_full()` accepts `on_page` (added in Task 2) but `_run`'s browser branch does not forward it to `_run_browser` yet, so `on_page` is silently never called: `test_browser_on_page_reports_page_index_cursor` fails with `assert [] == [{"start_url_index": 0, "page_index": 1}, ...]` (empty list — the callback never fired), not a `TypeError`.

- [ ] **Step 3: Thread the callback and fast-forward through the browser path**

First, restore the forwarding in `_run` that Task 2 deliberately left out (Task 2 could not forward to `_run_browser` before its signature accepted these parameters — now it can). In `packages/ingestion/src/jobfitengine_ingestion/discovery/service.py`, in `_run`, replace:

```python
        if stage.requires_browser:
            # _run_browser does not accept on_page/resume_state yet — that
            # lands in Task 3, which updates this call site too. Forwarding
            # them here now would raise TypeError on every browser-driven
            # portal, including ones that pass neither argument.
            return self._run_browser(
                portal, stage, mode=mode, seen_external_ids=seen_external_ids,
                run_id=run_id, started_at=started_at,
            )
```

with:

```python
        if stage.requires_browser:
            return self._run_browser(
                portal, stage, mode=mode, seen_external_ids=seen_external_ids,
                run_id=run_id, started_at=started_at,
                on_page=on_page, resume_state=resume_state,
            )
```

Then replace `_run_browser` in the same file (lines 242-279):

```python
    def _run_browser(
        self, portal: PortalConfig, stage: DiscoveryStage, *,
        mode: str, seen_external_ids: set[str] | None,
        run_id: str, started_at: datetime,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        """Browser-driven discovery for JS-rendered listing pages."""

        log = get_logger("ingestion", portal.id)
        browser_cfg = stage.browser
        assert browser_cfg is not None  # guaranteed by requires_browser branch
        browser = self._build_listing_browser(portal)
        max_pages = _max_pages(stage, mode)
        state = _RunState(mode=mode, run_id=run_id, seen_external_ids=seen_external_ids)

        resume_start_index = resume_state.get("start_url_index", 0) if resume_state else 0
        resume_page_index = resume_state.get("page_index", 0) if resume_state else 0

        try:
            for index, start_url in enumerate(stage.start_urls):
                if index < resume_start_index:
                    continue
                fast_forward = resume_page_index if index == resume_start_index else 0
                if self._walk_start_url_browser(
                    portal, stage, start_url, browser, browser_cfg, max_pages, state,
                    start_url_index=index, fast_forward_pages=fast_forward, on_page=on_page,
                ):
                    break
        finally:
            browser.close()

        log.info("discovery run complete (browser)", portal_id=portal.id,
                 mode=mode, listings=len(state.listings))
        return DiscoveryRun(
            portal_id=portal.id, mode=mode, run_id=run_id, started_at=started_at,
            listings=state.listings, fetched_urls=state.fetched_urls,
        )
```

Replace `_walk_start_url_browser` (lines 281-335):

```python
    def _walk_start_url_browser(
        self, portal: PortalConfig, stage: DiscoveryStage, start_url: str,
        browser: ListingPageBrowser, browser_cfg: BrowserConfig, max_pages: int | None,
        state: _RunState, *, start_url_index: int, fast_forward_pages: int,
        on_page: OnPageCallback | None,
    ) -> bool:
        """Paginate one ``start_url`` via the browser. Returns ``True`` if the run should stop entirely."""

        absolute_start = urljoin(portal.base_url + "/", start_url.lstrip("/"))
        state.fetched_urls.append(absolute_start)
        response = browser.navigate(
            absolute_start,
            wait_for_selector=browser_cfg.wait_for_selector,
            wait_until=browser_cfg.wait_until,
            timeout_ms=browser_cfg.navigation_timeout_ms,
        )

        page_index = 0
        # Fast-forward: replay navigation/clicks through already-completed
        # pages with no absorption or persistence. A killed browser session
        # has no stable mid-crawl URL to jump back to, so it must be
        # re-driven from the start up to where it previously reached.
        # Guarded on stage.pagination: _advance_browser_page asserts
        # pagination is configured, but on_page also fires for a portal
        # with no pagination block (its one page still gets absorbed before
        # the "no pagination -> stop" check). A kill in the narrow window
        # before that run is marked completed could persist a resume_state
        # with page_index=1 for such a portal; without this guard, resuming
        # it would crash instead of harmlessly re-walking page 1.
        while page_index < fast_forward_pages and stage.pagination is not None:
            next_response = self._advance_browser_page(
                browser=browser, stage=stage, browser_cfg=browser_cfg, response=response,
                absolute_start=absolute_start, page_index=page_index, fetched_urls=state.fetched_urls,
            )
            if next_response is None:
                return False
            response = next_response
            page_index += 1

        while True:
            if max_pages is not None and page_index >= max_pages:
                return False
            if response.status_code >= 400:
                return False
            new_count, stop = self._absorb_listings(
                items_seq=self._iter_html_listings(
                    portal, stage, response, response.final_url, state.run_id
                ),
                listings=state.listings,
                emitted=state.emitted_external_ids,
                stage=stage,
                mode=state.mode,
                seen=state.seen_external_ids,
            )
            if on_page is not None and new_count:
                new_listings = state.listings[-new_count:]
                on_page(new_listings, {"start_url_index": start_url_index, "page_index": page_index + 1})
            if stop:
                return True
            if stage.pagination is None or new_count == 0:
                return False

            next_response = self._advance_browser_page(
                browser=browser,
                stage=stage,
                browser_cfg=browser_cfg,
                response=response,
                absolute_start=absolute_start,
                page_index=page_index,
                fetched_urls=state.fetched_urls,
            )
            if next_response is None:
                return False
            response = next_response
            page_index += 1
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api sh -c 'cd /packages/ingestion && python -m pytest tests/test_discovery_resume_browser.py -v'`
Expected: all PASS

- [ ] **Step 5: Run the full existing click-button/browser test file to confirm no regression**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api sh -c 'cd /packages/ingestion && python -m pytest tests/test_click_button_discovery.py -v'`
Expected: all PASS, unchanged

- [ ] **Step 6: Commit**

```bash
git add packages/ingestion/src/jobfitengine_ingestion/discovery/service.py packages/ingestion/tests/test_discovery_resume_browser.py
git commit -m "Add per-page on_page callback and fast-forward resume to DiscoveryService browser path"
```

---

### Task 4: `DiscoveryRunService` — per-page persistence + resume detection (non-ATS)

**Files:**
- Modify: `apps/api/app/services/ingestion/discovery_run.py`
- Modify: `apps/api/tests/test_discovery_run_service.py`

**Interfaces:**
- Consumes: `DiscoveryService.run_full`/`run_incremental(..., on_page=..., resume_state=...)` from Tasks 2-3; `IngestionRun.resume_state` from Task 1.
- Produces: `DiscoveryRunService._enqueue(portal, portal_uid, run_id, listings, feed_cache, id_namespace=None, *, resume_state=None) -> int` (signature extended — still returns the enqueued count for the page passed in).

This task makes `run_for_portal` resumable for portals **without** an `ats:` block. ATS template portals are handled in Task 5 (their multi-company loop needs its own cursor dimension).

- [ ] **Step 1: Write the failing tests**

Add to `apps/api/tests/test_discovery_run_service.py`. First, add the missing import at the top of the file (needed to build a dangling run directly):

```python
from app.services.ingestion import persistence as P
```

Add a paginated fixture near `_REMOTE_YAML` (a plain, non-ATS JSON board with two pages — none of the existing fixtures in this file paginate):

```python
_PAGED_REMOTE_YAML = """
version: 1
portals:
  - id: lever-paged
    name: Lever Paged
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      start_urls: ["/v0/postings/lever?mode=json&page=1"]
      items_path: "$"
      external_id_path: "id"
      listing_url_path: "hostedUrl"
      pagination:
        strategy: page_param
        url_template: "/v0/postings/lever?mode=json&page={page}"
        start_page: 2
    scraping:
      driver: json_api
      input: remote
      detail_url_template: "/v0/postings/lever/{external_id}?mode=json"
      fields: { title: "text" }
"""
```

Add the tests (anywhere after `test_rerun_does_not_duplicate_open_jobs`):

```python
def test_paged_full_scan_enqueues_a_job_per_page_as_discovered(tmp_path):
    """Two pages must each land in the DB — not just a final all-at-once write."""
    sf = _sf()
    when = datetime(2026, 7, 1, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _PAGED_REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=1",
        [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"}],
    )
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=2",
        [{"id": "b", "hostedUrl": "https://jobs.lever.co/b"}],
    )
    # Full mode is unbounded — it only stops on an empty page (established
    # in Task 2), so page 3 must be registered as the terminator.
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json&page=3", [])
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.discovered == 2
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert len(jobs) == 2
        run = s.scalar(select(IngestionRun))
        assert run.status == "completed"


def test_completed_run_is_not_resumed(tmp_path):
    sf = _sf()
    when = datetime(2026, 7, 1, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json",
                       [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"}])
    spool = FilesystemSpoolStore(tmp_path / "spool")
    svc = _service(sf, spool, http, when)
    first = svc.run_for_portal(portal, mode="full")
    second = svc.run_for_portal(portal, mode="full")
    assert second.run_id != first.run_id


def test_resume_reuses_dangling_running_row_and_skips_processed_pages(tmp_path):
    sf = _sf()
    when = datetime(2026, 7, 1, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _PAGED_REMOTE_YAML)
    http = FakeHttpClient()
    # Page 1 is deliberately NOT registered — a resumed run must never re-fetch it.
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=2",
        [{"id": "b", "hostedUrl": "https://jobs.lever.co/b"}],
    )
    # Page 3 is the terminator: without the page_index fix below, the walk
    # would never even try to fetch it (it stops dead after page 2).
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json&page=3", [])
    spool = FilesystemSpoolStore(tmp_path / "spool")

    # Simulate a prior attempt that committed page 1 and was then killed:
    # an IngestionRun left "running" with a resume cursor pointing at page 2.
    # page_index=1 is required alongside next_url — it's what lets
    # PageParamStrategy compute page 3 (not page 2 again) as the next page.
    with sf() as s:
        portal_row = P.upsert_portal(s, portal, now=when)
        dangling = IngestionRun(
            portal_uid=portal_row.id, mode="full", status="running", started_at=when,
            listings_discovered=1, listings_enqueued=1,
            resume_state={"start_url_index": 0, "page_index": 1,
                          "next_url": "https://api.lever.co/v0/postings/lever?mode=json&page=2"},
        )
        s.add(dangling)
        s.commit()
        dangling_id = dangling.id

    svc = _service(sf, spool, http, when)
    summary = svc.run_for_portal(portal, mode="full")

    assert summary.run_id == dangling_id
    assert summary.discovered == 2  # 1 pre-existing + 1 from the resumed page
    assert summary.enqueued == 2
    # Proves the fix: pagination continues past the resumed page to its
    # terminator, rather than stopping after exactly one page.
    assert [c[0] for c in http.calls] == [
        "https://api.lever.co/v0/postings/lever?mode=json&page=2",
        "https://api.lever.co/v0/postings/lever?mode=json&page=3",
    ]
    with sf() as s:
        run = s.scalar(select(IngestionRun))
        assert run.status == "completed"


def test_kill_between_pages_leaves_prior_page_committed_and_resumable(tmp_path, monkeypatch):
    """If _enqueue raises on page 2, page 1's job must already be durably committed."""
    sf = _sf()
    when = datetime(2026, 7, 1, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _PAGED_REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=1",
        [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"}],
    )
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=2",
        [{"id": "b", "hostedUrl": "https://jobs.lever.co/b"}],
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    svc = _service(sf, spool, http, when)

    real_enqueue = svc._enqueue
    call_n = [0]

    def _boom(*args, **kwargs):
        call_n[0] += 1
        if call_n[0] == 2:
            raise RuntimeError("killed mid-run")
        return real_enqueue(*args, **kwargs)

    monkeypatch.setattr(svc, "_enqueue", _boom)

    with pytest.raises(RuntimeError, match="killed mid-run"):
        svc.run_for_portal(portal, mode="full")

    with sf() as s:
        run = s.scalar(select(IngestionRun))
        assert run.status == "failed"
        assert run.listings_enqueued == 1  # page 1 committed before the failure
        jobs = s.scalars(select(ScrapeJob)).all()
        assert len(jobs) == 1
        assert jobs[0].input_ref.endswith("/a?mode=json")
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api pytest tests/test_discovery_run_service.py -k "paged_full_scan or completed_run_is_not_resumed or resume_reuses or kill_between_pages" -v`
Expected: FAIL — `test_paged_full_scan_enqueues_a_job_per_page_as_discovered` fails because today's `run_for_portal` only fetches page 1 (no `on_page`/`resume_state` plumbing yet, and `_discover_one` still calls `discovery.run_full(portal)` with no callback, so pagination is never even exercised by `_enqueue`). The resume tests fail with `TypeError: 'resume_state' is an invalid keyword argument for IngestionRun` or `AttributeError` on `run.resume_state`.

- [ ] **Step 3: Update imports**

In `apps/api/app/services/ingestion/discovery_run.py`, change:

```python
from typing import Callable
```

to:

```python
from typing import Any, Callable
```

- [ ] **Step 4: Extend `_enqueue` to update run counters and the resume cursor in the same commit**

Replace the `_enqueue` signature and its post-loop commit block in `apps/api/app/services/ingestion/discovery_run.py` (currently lines 160-223). Keep the per-listing loop body (lines 177-214) exactly as-is; only the signature and the block after the loop change:

```python
    def _enqueue(  # pylint: disable=too-many-locals
        self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID,
        listings: list[DiscoveredListing], feed_cache: dict[str, HttpResponse],
        id_namespace: str | None = None, *, resume_state: dict[str, Any] | None = None,
    ) -> int:
        """Insert one queued ScrapeJob per listing that has no open job.

        Spool parts are written *before* the corresponding job row is committed
        so a queued row always has a backing spool object. If the savepoint-based
        job insert loses the race (concurrent discovery), the pre-written part is
        deleted. If the outer commit fails, all parts written in this call are
        rolled back via best-effort deletes.

        Also advances the owning ``IngestionRun``'s discovered/enqueued counters
        and ``resume_state`` in the same commit, so a kill right after this call
        returns leaves the run durably resumable from ``resume_state``.
        """
        now = self._clock()
        enqueued = 0
        written_spool_keys: list[str] = []
        log = get_logger("ingestion", portal.id)
        with self._sf() as session:
            open_refs = self._listings_with_open_jobs(session, portal_uid)
            for listing in listings:
                ref = P.upsert_listing_ref(
                    session, portal_uid=portal_uid,
                    external_id=_namespaced(id_namespace, listing.external_id),
                    canonical_url=listing.canonical_url, listing_url=listing.listing_url, now=now,
                )
                session.flush()
                if ref.id in open_refs:
                    log.debug("job skipped (open job exists)", external_id=listing.external_id)
                    continue
                kind, input_ref, source_page_url, spool_bytes = self._job_input_plan(
                    portal, listing, run_id, feed_cache, id_namespace=id_namespace)
                if spool_bytes is not None:
                    self._spool.put_part(input_ref, spool_bytes, content_type="application/octet-stream")
                    written_spool_keys.append(input_ref)
                    log.debug("spool part written", key=input_ref)
                try:
                    sp = session.begin_nested()
                    session.add(ScrapeJob(
                        portal_uid=portal_uid, source_listing_ref_uid=ref.id, run_uid=run_id,
                        driver=portal.scraping.driver, status="queued", kind=kind,
                        input_ref=input_ref, source_page_url=source_page_url,
                        scheduled_at=now, available_at=now, max_attempts=self._max_attempts,
                    ))
                    session.flush()
                    sp.commit()
                except Exception:  # noqa: BLE001 - unique index conflict from concurrent discovery
                    sp.rollback()
                    if spool_bytes is not None:
                        written_spool_keys.remove(input_ref)
                        with contextlib.suppress(Exception):
                            self._spool.delete_part(input_ref)
                    log.debug("job skipped (concurrent enqueue)", external_id=listing.external_id)
                    continue
                open_refs.add(ref.id)
                enqueued += 1
            try:
                run_row = session.get(IngestionRun, run_id)
                assert run_row is not None
                run_row.listings_discovered += len(listings)
                run_row.listings_enqueued += enqueued
                run_row.resume_state = resume_state
                session.commit()
            except Exception:
                log.warn("spool cleanup on commit failure", keys_count=len(written_spool_keys))
                for key in written_spool_keys:
                    with contextlib.suppress(Exception):
                        self._spool.delete_part(key)
                raise
        return enqueued
```

- [ ] **Step 5: Wire `_discover_one` to call `_enqueue` per page via `on_page`, and detect resume in the preamble**

Replace `run_for_portal` (currently lines 67-102):

```python
    def run_for_portal(self, portal: PortalConfig, *, mode: str) -> DiscoverySummary:
        now = self._clock()
        with self._sf() as session:
            portal_row = P.upsert_portal(session, portal, now=now)
            dangling = session.execute(
                select(IngestionRun)
                .where(
                    IngestionRun.portal_uid == portal_row.id,
                    IngestionRun.mode == mode,
                    IngestionRun.status == "running",
                )
                .order_by(IngestionRun.started_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            if dangling is not None:
                run_id, portal_uid = dangling.id, portal_row.id
                resume_state = dangling.resume_state
            else:
                run = IngestionRun(portal_uid=portal_row.id, mode=mode, status="running",
                                   started_at=now)
                session.add(run)
                session.commit()
                run_id, portal_uid = run.id, portal_row.id
                resume_state = None

        log = get_logger("ingestion", portal.id)
        log.info("discovery run started", portal_id=portal.id, mode=mode, run_id=str(run_id))

        try:
            if portal.ats is not None:
                # _discover_ats does not accept resume_state yet — Task 5
                # updates its signature and restores this forwarding
                # together, the same pattern as Task 3's _run_browser fix.
                self._discover_ats(portal, portal_uid, run_id, mode)
            else:
                self._discover_one(portal, portal_uid, run_id, mode, resume_state=resume_state)
            with self._sf() as session:
                run_row = session.get(IngestionRun, run_id)
                assert run_row is not None
                run_row.status = "completed"
                run_row.completed_at = self._clock()
                discovered, enqueued = run_row.listings_discovered, run_row.listings_enqueued
                session.commit()
            log.info("discovery run completed", portal_id=portal.id, mode=mode, run_id=str(run_id),
                     discovered=discovered, enqueued=enqueued)
        except Exception as exc:  # noqa: BLE001 - boundary: record + reraise
            log.error("discovery run failed", portal_id=portal.id, mode=mode,
                      run_id=str(run_id), exc=exc)
            self._fail_run(run_id, str(exc))
            raise

        return DiscoverySummary(run_id=run_id, portal_id=portal.id, mode=mode,
                                discovered=discovered, enqueued=enqueued)
```

**Why the final block changed:** `listings_discovered`/`listings_enqueued` are now accumulated incrementally by `_enqueue` (Step 4) across every page, including any that were already committed before a resume. Overwriting them here with `_discover_one`/`_discover_ats`'s return value (which only reflects *this invocation's* delta) would silently drop pre-resume counts. Reading them back off `run_row` instead makes the summary always reflect the true, full-run totals.

Replace `_discover_one` (currently lines 104-126):

```python
    def _discover_one(
        self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID, mode: str,
        id_namespace: str | None = None, resume_state: dict[str, Any] | None = None,
    ) -> tuple[int, int]:
        """Run discovery + enqueue for one concrete (non-template) portal.

        ``id_namespace`` (an ATS slug) prefixes the stored ref/spool identity so
        per-board-colliding ids stay unique under one portal; feed-part
        selection still uses the raw id.

        Persistence happens per page via the ``on_page`` callback passed into
        ``DiscoveryService`` — ``_enqueue`` (Task 4, Step 4) both writes the
        page's refs/jobs and advances the owning ``IngestionRun``'s counters
        and resume cursor in one commit. The totals returned here are only
        this call's own delta, used by ``_discover_ats`` for per-company
        logging; the durable totals live on the ``IngestionRun`` row.
        """
        http = self._policy_factory(portal, self._http)
        discovery = DiscoveryService(http, clock=self._clock)
        totals = {"discovered": 0, "enqueued": 0}

        def on_page(new_listings: list[DiscoveredListing], resume: dict[str, Any]) -> None:
            enqueued = self._enqueue(
                portal, portal_uid, run_id, new_listings, discovery.fetch_cache,
                id_namespace=id_namespace, resume_state=resume,
            )
            totals["discovered"] += len(new_listings)
            totals["enqueued"] += enqueued

        if mode == "full":
            discovery.run_full(portal, on_page=on_page, resume_state=resume_state)
        else:
            seen = self._seen_external_ids(portal_uid)
            if id_namespace:
                prefix = f"{id_namespace}:"
                seen = {e[len(prefix):] for e in seen if e.startswith(prefix)}
            discovery.run_incremental(portal, seen_external_ids=seen, on_page=on_page, resume_state=resume_state)
        return totals["discovered"], totals["enqueued"]
```

Leave `_discover_ats` as-is for this task (Task 5 updates it) — for now it still calls `self._discover_one(concrete, portal_uid, run_id, mode, id_namespace=id_namespace)` with no `resume_state`, which is fine since `resume_state=None` is the default.

- [ ] **Step 6: Run the new and existing tests**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api pytest tests/test_discovery_run_service.py -v`
Expected: all PASS, including every pre-existing test in the file (`test_remote_discovery_enqueues_one_job_per_listing`, `test_feed_split_discovery_spools_parts`, `test_enqueue_failure_marks_run_failed`, `test_rerun_does_not_duplicate_open_jobs`, `test_spool_parts_cleaned_up_on_outer_commit_failure`, the ATS tests, etc.) — none of their assertions depend on how many times `_enqueue` is called, only on final DB state, and all their fixtures are single-page so `_enqueue` still runs exactly once per portal, matching today's session-call sequence.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/services/ingestion/discovery_run.py apps/api/tests/test_discovery_run_service.py
git commit -m "Persist discovery per page with a resumable cursor (non-ATS portals)"
```

---

### Task 5: `DiscoveryRunService` — ATS per-company resume

**Files:**
- Modify: `apps/api/app/services/ingestion/discovery_run.py`
- Modify: `apps/api/tests/test_discovery_run_service.py`

**Interfaces:**
- Consumes: `_discover_one(..., resume_state=...)` from Task 4.
- Produces: ATS `resume_state` shape adds `"ats_slug_index": int` alongside whichever inner HTTP/browser cursor applies.

- [ ] **Step 1: Write the failing test**

Add to `apps/api/tests/test_discovery_run_service.py`, after `test_ats_discovery_with_no_companies_is_empty_completed_run`:

```python
def test_ats_resume_skips_already_completed_company_slugs(tmp_path):
    sf = _sf()
    when = datetime(2026, 7, 1, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _ATS_FEED_YAML)
    with sf() as s:
        s.add_all([
            canonical.Company(name_canonical="acme", display_name="Acme",
                              match_key="acme", ats_portal="ashby", ats_slug="acme"),
            canonical.Company(name_canonical="globex", display_name="Globex",
                              match_key="globex", ats_portal="ashby", ats_slug="globex"),
        ])
        s.commit()
    http = FakeHttpClient()
    # acme's board is deliberately NOT registered — a resumed run must
    # never re-fetch a company slug that already completed.
    http.register_json("https://api.ashbyhq.com/posting-api/job-board/globex",
                       {"jobs": [{"id": "g1", "url": "https://x/g1", "title": "G1"}]})
    spool = FilesystemSpoolStore(tmp_path / "spool")

    with sf() as s:
        portal_row = P.upsert_portal(s, portal, now=when)
        dangling = IngestionRun(
            portal_uid=portal_row.id, mode="full", status="running", started_at=when,
            listings_discovered=1, listings_enqueued=1,
            resume_state={"ats_slug_index": 1},
        )
        s.add(dangling)
        s.commit()
        dangling_id = dangling.id

    svc = _service(sf, spool, http, when)
    summary = svc.run_for_portal(portal, mode="full")

    assert summary.run_id == dangling_id
    assert summary.enqueued == 2  # 1 pre-existing (acme) + 1 new (globex)
    assert [c[0] for c in http.calls] == [
        "https://api.ashbyhq.com/posting-api/job-board/globex"
    ]
    with sf() as s:
        run = s.scalar(select(IngestionRun))
        assert run.status == "completed"
        assert run.resume_state == {"ats_slug_index": 2}
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api pytest tests/test_discovery_run_service.py -k test_ats_resume_skips_already_completed_company_slugs -v`
Expected: FAIL — the resumed run re-fetches `acme`'s board too (`http.calls` includes a URL that was never registered, raising `AssertionError` from `FakeHttpClient`).

- [ ] **Step 3: Make `_ats_slugs` ordering deterministic**

A slug-index cursor is only meaningful if the same index always names the same company across the interrupted run and the resumed one. The current query has no `ORDER BY`, so ordering is unspecified. In `apps/api/app/services/ingestion/discovery_run.py`, replace `_ats_slugs` (currently lines 152-158):

```python
    def _ats_slugs(self, system: str) -> list[str]:
        with self._sf() as session:
            return list(session.scalars(
                select(Company.ats_slug)
                .where(Company.ats_portal == system, Company.ats_slug.is_not(None))
                .distinct()
                .order_by(Company.ats_slug)
            ))
```

- [ ] **Step 4: Restore `run_for_portal`'s forwarding to `_discover_ats`, then wire slug-index resume**

Task 4 deliberately left `run_for_portal`'s ATS branch calling `self._discover_ats(portal, portal_uid, run_id, mode)` with no `resume_state`, since `_discover_ats` didn't accept it yet. Now that this task gives `_discover_ats` a `resume_state` parameter, restore the forwarding. In `apps/api/app/services/ingestion/discovery_run.py`, in `run_for_portal`, replace:

```python
            if portal.ats is not None:
                # _discover_ats does not accept resume_state yet — Task 5
                # updates its signature and restores this forwarding
                # together, the same pattern as Task 3's _run_browser fix.
                self._discover_ats(portal, portal_uid, run_id, mode)
```

with:

```python
            if portal.ats is not None:
                self._discover_ats(portal, portal_uid, run_id, mode, resume_state=resume_state)
```

Then replace `_discover_ats` (currently lines 128-150):

```python
    def _discover_ats(
        self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID, mode: str,
        resume_state: dict[str, Any] | None = None,
    ) -> tuple[int, int]:
        """Expand an ATS template portal across its registered companies.

        Each company's slug is substituted into a concrete PortalConfig and run
        through the standard discovery path, all under the one ATS IngestionPortal.

        ``resume_state["ats_slug_index"]`` (when present) names the first
        not-yet-completed slug; earlier slugs are skipped entirely. The slug
        currently in progress also receives the rest of ``resume_state`` (its
        own HTTP/browser cursor) so a kill mid-page within one company resumes
        that company's own walk, not just the company boundary.
        """
        assert portal.ats is not None  # caller guards; satisfies the type checker
        log = get_logger("ingestion", portal.id)
        system = portal.ats.system
        namespaced = system in _NAMESPACED_ATS_SYSTEMS
        total_discovered = total_enqueued = 0
        slugs = self._ats_slugs(system)
        resume_slug_index = resume_state.get("ats_slug_index", 0) if resume_state else 0
        for index, slug in enumerate(slugs):
            if index < resume_slug_index:
                continue
            concrete = materialize_ats_portal(portal, slug)
            id_namespace = slug if namespaced else None
            inner_resume = resume_state if index == resume_slug_index else None
            discovered, enqueued = self._discover_one(
                concrete, portal_uid, run_id, mode, id_namespace=id_namespace,
                resume_state=inner_resume,
            )
            total_discovered += discovered
            total_enqueued += enqueued
            log.info("ats company discovered", portal_id=portal.id, ats_slug=slug,
                     discovered=discovered, enqueued=enqueued)
            self._advance_ats_slug_cursor(run_id, index + 1)
        return total_discovered, total_enqueued

    def _advance_ats_slug_cursor(self, run_id: uuid.UUID, next_slug_index: int) -> None:
        with self._sf() as session:
            run_row = session.get(IngestionRun, run_id)
            assert run_row is not None
            run_row.resume_state = {"ats_slug_index": next_slug_index}
            session.commit()
```

**Correction found during implementation (do not skip):** the code above alone loses `ats_slug_index` the moment a company being resumed *or freshly started* commits its own first page. `_enqueue` (Task 4) writes `run_row.resume_state = resume_state` as a full replacement, and the per-page `resume` dict `_discover_one`'s `on_page` closure builds (Task 4) only ever contains `start_url_index`/`next_url` (HTTP) or `start_url_index`/`page_index` (browser) — never `ats_slug_index`. So as soon as company `index`'s own first page commits, the `{"ats_slug_index": index}` that `_advance_ats_slug_cursor` set for the *previous* company is overwritten with a dict that has no `ats_slug_index` key at all. A kill anywhere during company `index`'s processing (not just company-boundary crashes) then loses track of every company before it — resuming would restart from slug 0, re-processing (and double-counting) every already-completed company, not just the narrow race the earlier review flagged.

Fix by giving `_discover_one` an `ats_slug_index` parameter that its `on_page` closure merges into every page's resume payload, so the currently-in-progress company's index survives every intermediate page commit, not just the moment between companies.

Replace `_discover_one`'s signature and `on_page` closure (from Task 4 — currently near the top of the class):

```python
    def _discover_one(
        self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID, mode: str,
        id_namespace: str | None = None, resume_state: dict[str, Any] | None = None,
        *, ats_slug_index: int | None = None,
    ) -> tuple[int, int]:
        """Run discovery + enqueue for one concrete (non-template) portal.

        ``id_namespace`` (an ATS slug) prefixes the stored ref/spool identity so
        per-board-colliding ids stay unique under one portal; feed-part
        selection still uses the raw id.

        Persistence happens per page via the ``on_page`` callback passed into
        ``DiscoveryService`` — ``_enqueue`` both writes the page's refs/jobs
        and advances the owning ``IngestionRun``'s counters and resume cursor
        in one commit. The totals returned here are only this call's own
        delta, used by ``_discover_ats`` for per-company logging; the durable
        totals live on the ``IngestionRun`` row.

        ``ats_slug_index``, when set, is merged into every page's persisted
        resume cursor so a kill mid-company preserves which company is in
        progress — without it, the first page committed after
        ``_advance_ats_slug_cursor`` runs would silently drop that value,
        since a page's own resume payload never carries it otherwise.
        """
        http = self._policy_factory(portal, self._http)
        discovery = DiscoveryService(http, clock=self._clock)
        totals = {"discovered": 0, "enqueued": 0}

        def on_page(new_listings: list[DiscoveredListing], resume: dict[str, Any]) -> None:
            page_resume = (
                {**resume, "ats_slug_index": ats_slug_index}
                if ats_slug_index is not None else resume
            )
            enqueued = self._enqueue(
                portal, portal_uid, run_id, new_listings, discovery.fetch_cache,
                id_namespace=id_namespace, resume_state=page_resume,
            )
            totals["discovered"] += len(new_listings)
            totals["enqueued"] += enqueued

        if mode == "full":
            discovery.run_full(portal, on_page=on_page, resume_state=resume_state)
        else:
            seen = self._seen_external_ids(portal_uid)
            if id_namespace:
                prefix = f"{id_namespace}:"
                seen = {e[len(prefix):] for e in seen if e.startswith(prefix)}
            discovery.run_incremental(portal, seen_external_ids=seen, on_page=on_page, resume_state=resume_state)
        return totals["discovered"], totals["enqueued"]
```

And update `_discover_ats`'s call to pass it:

```python
            discovered, enqueued = self._discover_one(
                concrete, portal_uid, run_id, mode, id_namespace=id_namespace,
                resume_state=inner_resume, ats_slug_index=index,
            )
```

Non-ATS callers (`run_for_portal`'s non-ATS branch) don't pass `ats_slug_index`, so it defaults to `None` and `page_resume` equals `resume` unchanged — zero behavior change there.

Add a regression test proving the fix: a multi-page ATS company (a `discovery.pagination` block on an ATS-template YAML fixture — `materialize_ats_portal` substitutes `{site}` recursively through the whole config via `_replace_site`, so `{site}` works inside a pagination `url_template` too, while `{page}`/`{cursor}` survive for the pagination strategy). The test should: register a company's board across 2+ pages, kill mid-way through that company's *second* page (not at a company boundary), and assert the persisted `resume_state` still contains the correct `ats_slug_index` for the in-progress company alongside its own inner HTTP cursor — proving a subsequent resume would continue that company's own pagination rather than restarting the whole ATS portal from slug 0.

- [ ] **Step 5: Run the new and existing tests**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api pytest tests/test_discovery_run_service.py -v`
Expected: all PASS, including `test_ats_discovery_expands_per_registered_company`, `test_ats_discovery_with_no_companies_is_empty_completed_run`, `test_greenhouse_namespaces_colliding_external_ids`, `test_per_account_ats_namespaces_colliding_external_ids` (none assert on slug processing order, only on final totals/sets).

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/ingestion/discovery_run.py apps/api/tests/test_discovery_run_service.py
git commit -m "Resume ATS template portal discovery from the last completed company slug"
```

---

### Task 6: Full regression verification

**Files:** none modified — verification only.

- [ ] **Step 1: Run the full `packages/ingestion` test suite**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec -w /packages/ingestion api python -m pytest`
Expected: all PASS

- [ ] **Step 2: Run the full `apps/api` test suite**

Run: `docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api pytest`
Expected: all PASS

- [ ] **Step 3: Run lint and type checks on every changed file**

Run:
```bash
docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec -w /packages/ingestion api ruff check src tests
docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec -w /packages/ingestion api mypy src
docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api ruff check app/services/ingestion/discovery_run.py app/models/ingestion.py
docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec api mypy app/services/ingestion/discovery_run.py app/models/ingestion.py
```
Expected: no errors

- [ ] **Step 4: Manually verify against the real `eu-remote-jobs` portal that motivated this work**

Run: `make full-scan-portal portal=eu-remote-jobs`, let it run for ~30 seconds, then `Ctrl+C` (or `docker-compose exec api pkill -f app.scripts.full_scan`) to kill it mid-scan.

Check the DB:
```bash
docker-compose -f docker-compose.yml -f docker-compose.dev.yml exec -T postgres psql -U jobfitengine -d jobfitengine -c \
  "SELECT status, listings_discovered, listings_enqueued, resume_state FROM ingestion_runs ORDER BY started_at DESC LIMIT 1;"
```
Expected: `status=running`, `listings_discovered`/`listings_enqueued` > 0, `resume_state` populated with a `next_url`. Some `scrape_jobs` rows should already exist for that run.

Run `make full-scan-portal portal=eu-remote-jobs` again. Expected: it resumes (the logs — now correctly gated by `LOG_LEVEL`, per the earlier `full_scan.py` fix — should show the first fetched URL matching the stored `resume_state.next_url`, not page 1).

This step is exploratory verification, not a permanent automated test — no commit needed.

---

### Task 7: Documentation

**Files:**
- Modify: `docs/components/ingestion/README.md`

- [ ] **Step 1: Read the current file to find where discovery/full-scan behavior is documented**

Run: `grep -n "full sweep\|unbounded\|IngestionRun\|resume" docs/components/ingestion/README.md`

- [ ] **Step 2: Add a subsection describing resumability**

Add a short subsection (near wherever full-scan/pagination behavior is currently described) covering:
- Discovery now persists each page's listings immediately (upsert refs + enqueue `ScrapeJob` rows) rather than buffering the whole run in memory.
- A killed/crashed run leaves its `IngestionRun` row `status="running"` with a `resume_state` cursor; the next invocation for the same portal + mode detects it and resumes from the last committed page instead of restarting from page 1.
- ATS template portals additionally resume from the last completed company slug (`resume_state.ats_slug_index`).
- Known limitation: no lock against two processes resuming the same dangling row concurrently (link to spec Section 4: `docs/superpowers/specs/2026-07-01-resumable-discovery-persistence-design.md`).

Match the existing doc's heading style and tone (read a few surrounding sections first to keep voice consistent — do not restructure unrelated parts of the file).

- [ ] **Step 3: Commit**

```bash
git add docs/components/ingestion/README.md
git commit -m "Document resumable per-page discovery persistence"
```
