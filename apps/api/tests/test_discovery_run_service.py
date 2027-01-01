import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import pytest

from _support import configure_sqlite_savepoints

from opencareerbazaar_ingestion import (
    DiscoveredListing,
    DiscoveryFetchError,
    FakeHttpClient,
    FilesystemSpoolStore,
    HttpResponse,
    load_portal_config,
)
from app.db.base import Base
from app.models import IngestionRun, ScrapeJob, SourceListingRef
from app.models import canonical
from app.services.ingestion import persistence as P
from app.services.ingestion.discovery_run import DiscoveryRunService, _safe

_REMOTE_YAML = """
version: 1
portals:
  - id: lever-test
    name: Lever Test
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      start_urls: ["/v0/postings/lever?mode=json"]
      items_path: "$"
      external_id_path: "id"
      listing_url_path: "hostedUrl"
    scraping:
      driver: json_api
      input: remote
      detail_url_template: "/v0/postings/lever/{external_id}?mode=json"
      fields: { title: "text" }
"""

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

_FEED_YAML = """
version: 1
portals:
  - id: ashby-test
    name: Ashby Test
    base_url: https://ashby.test
    default_driver: json_api
    discovery:
      start_urls: ["/jobs"]
      items_path: "jobs"
      external_id_path: "id"
      listing_url_path: "url"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "id" }
      fields: { title: "title" }
"""


def _sf():
    engine = configure_sqlite_savepoints(
        create_engine(
            "sqlite+pysqlite:///:memory:",
            future=True,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    )
    with engine.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys = ON")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _portal(tmp_path, yaml_text):
    p = tmp_path / "p.yml"
    p.write_text(yaml_text, encoding="utf-8")
    return load_portal_config(p, env={}).portals[0]


def _service(sf, spool, http, when):
    return DiscoveryRunService(
        session_factory=sf,
        http=http,
        spool=spool,
        clock=lambda: when,
        policy_factory=lambda portal, h: h,
    )


def test_remote_discovery_enqueues_one_job_per_listing(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json",
        [
            {"id": "a", "hostedUrl": "https://jobs.lever.co/a"},
            {"id": "b", "hostedUrl": "https://jobs.lever.co/b"},
        ],
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert {j.kind for j in jobs} == {"remote"}
        assert all(j.input_ref.startswith("https://api.lever.co/v0/postings/lever/") for j in jobs)
        assert all(j.status == "queued" for j in jobs)
        assert s.scalar(select(IngestionRun)).listings_enqueued == 2


def test_feed_split_discovery_spools_parts(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _FEED_YAML)
    http = FakeHttpClient()
    http.register_json(
        "https://ashby.test/jobs",
        {
            "jobs": [
                {"id": "a", "url": "https://ashby.test/a", "title": "A"},
                {"id": "b", "url": "https://ashby.test/b", "title": "B"},
            ]
        },
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert {j.kind for j in jobs} == {"spool"}
        for j in jobs:
            part = spool.open_part(j.input_ref)  # spooled, readable
            assert b'"id"' in part


def test_enqueue_failure_marks_run_failed(tmp_path, monkeypatch):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json",
        [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"}],
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    svc = _service(sf, spool, http, when)

    def _boom(*args: object, **kwargs: object) -> int:
        raise RuntimeError("spool exploded")

    monkeypatch.setattr(svc, "_enqueue", _boom)
    import pytest

    with pytest.raises(RuntimeError, match="spool exploded"):
        svc.run_for_portal(portal, mode="full")
    with sf() as s:
        run = s.scalar(select(IngestionRun))
        assert run is not None
        assert run.status == "failed"


def test_rerun_does_not_duplicate_open_jobs(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json",
        [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"}],
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    svc = _service(sf, spool, http, when)
    svc.run_for_portal(portal, mode="full")
    second = svc.run_for_portal(portal, mode="full")
    assert second.enqueued == 0  # existing open job blocks a duplicate
    with sf() as s:
        assert len(s.scalars(select(ScrapeJob)).all()) == 1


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
    # Full-mode pagination is unbounded and only halts on an empty page
    # (see DiscoveryService._max_pages / pagination.py) — page 3 must be
    # registered as empty so the walk terminates after page 2.
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=3",
        [],
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.discovered == 2
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert len(jobs) == 2
        run = s.scalar(select(IngestionRun))
        assert run.status == "completed"


def test_paged_full_scan_records_per_page_stats(tmp_path):
    """Every walked page — including the empty terminator — lands in
    pages_crawled / page_stats with its own new-listings count."""
    sf = _sf()
    when = datetime(2026, 7, 1, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _PAGED_REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=1",
        [
            {"id": "a", "hostedUrl": "https://jobs.lever.co/a"},
            {"id": "b", "hostedUrl": "https://jobs.lever.co/b"},
        ],
    )
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=2",
        [{"id": "c", "hostedUrl": "https://jobs.lever.co/c"}],
    )
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=3",
        [],
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    with sf() as s:
        run = s.scalar(select(IngestionRun))
        assert run.pages_crawled == 3
        assert run.page_stats == [
            {
                "index": 0,
                "url": "https://api.lever.co/v0/postings/lever?mode=json&page=1",
                "listings_new": 2,
                "fetched_at": when.isoformat(),
            },
            {
                "index": 1,
                "url": "https://api.lever.co/v0/postings/lever?mode=json&page=2",
                "listings_new": 1,
                "fetched_at": when.isoformat(),
            },
            {
                "index": 2,
                "url": "https://api.lever.co/v0/postings/lever?mode=json&page=3",
                "listings_new": 0,
                "fetched_at": when.isoformat(),
            },
        ]
        # The page descriptor is stripped before the cursor is persisted.
        assert run.resume_state is None


def test_open_jobs_are_queried_once_per_walk_not_once_per_page(tmp_path, monkeypatch):
    """Regression test: with per-page persistence, re-querying the portal's
    open-jobs set inside _enqueue would re-scan it on every page (quadratic
    over a long walk). It must be loaded once per _discover_one call and
    mutated in place across pages instead."""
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
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json&page=3",
        [],
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    svc = _service(sf, spool, http, when)

    real_query = svc._listings_with_open_jobs
    call_n = [0]

    def _counted(*args, **kwargs):
        call_n[0] += 1
        return real_query(*args, **kwargs)

    monkeypatch.setattr(svc, "_listings_with_open_jobs", _counted)

    summary = svc.run_for_portal(portal, mode="full")

    assert summary.discovered == 2
    assert call_n[0] == 1


def test_completed_run_is_not_resumed(tmp_path):
    sf = _sf()
    when = datetime(2026, 7, 1, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever?mode=json",
        [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"}],
    )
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
            portal_uid=portal_row.id,
            mode="full",
            status="running",
            started_at=when - timedelta(days=2),
            listings_discovered=1,
            listings_enqueued=1,
            resume_state={
                "start_url_index": 0,
                "page_index": 1,
                "next_url": "https://api.lever.co/v0/postings/lever?mode=json&page=2",
            },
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
        assert run.resume_state is None
        # Otherwise the scheduler would find the portal due again at once.
        assert run.started_at == when.replace(tzinfo=None)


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


# ---------------------------------------------------------------------------
# _safe unit tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value,expected",
    [
        ("abc-123_DEF", "abc-123_DEF"),  # already safe
        ("hello world", "hello_world"),  # space replaced
        ("job/listing.json", "job_listing_json"),  # slashes and dots replaced
        ("", "unknown"),  # empty → fallback sentinel
        ("!!!###", "______"),  # all-unsafe chars → underscores (non-empty)
    ],
)
def test_safe_sanitizes_filenames(value: str, expected: str) -> None:
    assert _safe(value) == expected


# ---------------------------------------------------------------------------
# _feed_bytes_for unit tests
# ---------------------------------------------------------------------------


def _listing(external_id: str, source_page_url: str) -> DiscoveredListing:
    return DiscoveredListing(
        portal_id="test-portal",
        external_id=external_id,
        source_page_url=source_page_url,
        canonical_url="https://example.com/jobs/" + external_id,
        listing_url="https://example.com/jobs/" + external_id,
        discovered_at=datetime(2026, 5, 30, tzinfo=timezone.utc),
        run_id=str(uuid.uuid4()),
    )


def _resp(content: bytes) -> HttpResponse:
    return HttpResponse(
        status_code=200, final_url="https://example.com/feed", headers={}, content=content
    )


def test_feed_bytes_for_returns_content_bytes() -> None:
    listing = _listing("x", "https://example.com/feed")
    result = DiscoveryRunService._feed_bytes_for(
        listing, {"https://example.com/feed": _resp(b'{"id":"x"}')}
    )
    assert result == b'{"id":"x"}'


def test_feed_bytes_for_falls_back_to_first_cache_entry() -> None:
    listing = _listing("y", "https://example.com/other-page")
    result = DiscoveryRunService._feed_bytes_for(
        listing, {"https://example.com/feed": _resp(b"fallback")}
    )
    assert result == b"fallback"


def test_feed_bytes_for_raises_when_cache_is_empty() -> None:
    listing = _listing("z", "https://example.com/feed")
    with pytest.raises(RuntimeError, match="no cached feed for listing 'z'"):
        DiscoveryRunService._feed_bytes_for(listing, {})


# ---------------------------------------------------------------------------
# _remote_url unit tests
# ---------------------------------------------------------------------------


def test_remote_url_no_template_returns_listing_url(tmp_path: object) -> None:
    portal = _portal(tmp_path, _FEED_YAML)  # type: ignore[arg-type]
    listing = _listing("abc", "https://ashby.test/jobs")
    result = DiscoveryRunService._remote_url(portal, listing)
    assert result == "https://example.com/jobs/abc"


def test_remote_url_relative_template_joins_base_url(tmp_path: object) -> None:
    portal = _portal(tmp_path, _REMOTE_YAML)  # type: ignore[arg-type]
    listing = _listing("abc", "https://api.lever.co/v0/postings/lever?mode=json")
    result = DiscoveryRunService._remote_url(portal, listing)
    assert result == "https://api.lever.co/v0/postings/lever/abc?mode=json"


def test_remote_url_absolute_template_returned_as_is(tmp_path: object) -> None:
    portal = _portal(tmp_path, _REMOTE_YAML)  # type: ignore[arg-type]
    abs_portal = portal.model_copy(
        update={
            "scraping": portal.scraping.model_copy(
                update={"detail_url_template": "https://other.example.com/jobs/{external_id}"}
            )
        }
    )
    listing = _listing("xyz", "https://api.lever.co/board")
    result = DiscoveryRunService._remote_url(abs_portal, listing)
    assert result == "https://other.example.com/jobs/xyz"


# ---------------------------------------------------------------------------
# Spool commit-failure cleanup: spool parts deleted when outer commit fails
# ---------------------------------------------------------------------------

_ATS_FEED_YAML = """
version: 1
portals:
  - id: ashby
    name: Ashby
    base_url: https://api.ashbyhq.com
    default_driver: json_api
    ats:
      system: ashby
    discovery:
      start_urls: ["/posting-api/job-board/{site}"]
      items_path: "jobs"
      external_id_path: "id"
      listing_url_path: "url"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "id" }
      fields: { title: "title" }
"""


def test_ats_discovery_expands_per_registered_company(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _ATS_FEED_YAML)
    with sf() as s:
        s.add_all(
            [
                canonical.Company(
                    name_canonical="acme",
                    display_name="Acme",
                    match_key="acme",
                    ats_portal="ashby",
                    ats_slug="acme",
                ),
                canonical.Company(
                    name_canonical="globex",
                    display_name="Globex",
                    match_key="globex",
                    ats_portal="ashby",
                    ats_slug="globex",
                ),
            ]
        )
        s.commit()
    http = FakeHttpClient()
    http.register_json(
        "https://api.ashbyhq.com/posting-api/job-board/acme",
        {"jobs": [{"id": "a1", "url": "https://x/a1", "title": "A1"}]},
    )
    http.register_json(
        "https://api.ashbyhq.com/posting-api/job-board/globex",
        {"jobs": [{"id": "g1", "url": "https://x/g1", "title": "G1"}]},
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert len(jobs) == 2
        assert len({j.portal_uid for j in jobs}) == 1  # one ashby IngestionPortal


def _run_acme_board(tmp_path, *, mode, jobs, verified_at, seen=()):
    """Discover one registered board and return the company's verified mark."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _ATS_FEED_YAML)
    with sf() as s:
        s.add(
            canonical.Company(
                name_canonical="acme",
                display_name="Acme",
                match_key="acme",
                ats_portal="ashby",
                ats_slug="acme",
                ats_verified_at=verified_at,
            )
        )
        portal_row = P.upsert_portal(s, portal, now=when)
        s.flush()
        for external_id in seen:
            s.add(
                SourceListingRef(
                    portal_uid=portal_row.id,
                    external_id=external_id,
                    canonical_url=f"https://x/{external_id}",
                    listing_url=f"https://x/{external_id}",
                )
            )
        s.commit()
    http = FakeHttpClient()
    http.register_json("https://api.ashbyhq.com/posting-api/job-board/acme", {"jobs": jobs})
    _service(sf, FilesystemSpoolStore(tmp_path / "spool"), http, when).run_for_portal(
        portal, mode=mode
    )
    with sf() as s:
        slugs = set(s.scalars(select(ScrapeJob.ats_slug)))
        return s.scalar(select(canonical.Company.ats_verified_at)), slugs


_ACME_JOBS = [{"id": "a1", "url": "https://x/a1", "title": "A1"}]
_EARLIER = datetime(2026, 5, 1)


@pytest.mark.parametrize("mode", ["full", "incremental"])
def test_board_with_jobs_becomes_verified_and_jobs_carry_its_slug(tmp_path, mode):
    verified_at, slugs = _run_acme_board(tmp_path, mode=mode, jobs=_ACME_JOBS, verified_at=None)
    assert verified_at is not None
    assert slugs == {"acme"}


def test_empty_board_loses_its_verified_mark(tmp_path):
    verified_at, _ = _run_acme_board(tmp_path, mode="full", jobs=[], verified_at=_EARLIER)
    assert verified_at is None


def test_unreachable_board_is_unverified_and_does_not_stop_the_others(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    with sf() as s:
        s.add_all(
            [
                canonical.Company(
                    name_canonical=slug,
                    display_name=slug,
                    match_key=slug,
                    ats_portal="ashby",
                    ats_slug=slug,
                    ats_verified_at=_EARLIER,
                )
                for slug in ("closed", "globex")
            ]
        )
        s.commit()
    http = FakeHttpClient()
    board = "https://api.ashbyhq.com/posting-api/job-board/"
    http.register(board + "closed", HttpResponse(404, board + "closed", {}, b""))
    http.register_json(board + "globex", {"jobs": _ACME_JOBS})
    summary = _service(sf, FilesystemSpoolStore(tmp_path / "spool"), http, when).run_for_portal(
        _portal(tmp_path, _ATS_FEED_YAML), mode="full"
    )
    assert summary.enqueued == 1
    with sf() as s:
        marks = dict(
            s.execute(select(canonical.Company.ats_slug, canonical.Company.ats_verified_at)).all()
        )
        assert marks["closed"] is None and marks["globex"] is not None
        assert s.scalar(select(IngestionRun.status)) == "completed"


def test_run_fails_when_the_site_refuses_the_first_page(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    url = "https://api.lever.co/v0/postings/lever?mode=json"
    http = FakeHttpClient()
    http.register(url, HttpResponse(403, url, {}, b"denied"))
    with pytest.raises(DiscoveryFetchError):
        _service(sf, FilesystemSpoolStore(tmp_path / "spool"), http, when).run_for_portal(
            _portal(tmp_path, _REMOTE_YAML), mode="full"
        )
    with sf() as s:
        run = s.scalar(select(IngestionRun))
        assert run.status == "failed" and "HTTP 403" in run.error


def test_incremental_run_without_new_jobs_keeps_the_verified_mark(tmp_path):
    verified_at, _ = _run_acme_board(
        tmp_path, mode="incremental", jobs=_ACME_JOBS, verified_at=_EARLIER, seen=("a1",)
    )
    assert verified_at == _EARLIER


def test_ats_discovery_with_no_companies_is_empty_completed_run(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _ATS_FEED_YAML)
    http = FakeHttpClient()
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.discovered == 0 and summary.enqueued == 0
    with sf() as s:
        assert s.scalar(select(IngestionRun)).status == "completed"


def test_ats_resume_skips_already_completed_company_slugs(tmp_path):
    sf = _sf()
    when = datetime(2026, 7, 1, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _ATS_FEED_YAML)
    with sf() as s:
        s.add_all(
            [
                canonical.Company(
                    name_canonical="acme",
                    display_name="Acme",
                    match_key="acme",
                    ats_portal="ashby",
                    ats_slug="acme",
                ),
                canonical.Company(
                    name_canonical="globex",
                    display_name="Globex",
                    match_key="globex",
                    ats_portal="ashby",
                    ats_slug="globex",
                ),
            ]
        )
        s.commit()
    http = FakeHttpClient()
    # acme's board is deliberately NOT registered — a resumed run must
    # never re-fetch a company slug that already completed.
    http.register_json(
        "https://api.ashbyhq.com/posting-api/job-board/globex",
        {"jobs": [{"id": "g1", "url": "https://x/g1", "title": "G1"}]},
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")

    with sf() as s:
        portal_row = P.upsert_portal(s, portal, now=when)
        dangling = IngestionRun(
            portal_uid=portal_row.id,
            mode="full",
            status="running",
            started_at=when,
            listings_discovered=1,
            listings_enqueued=1,
            resume_state={"ats_slug_index": 1},
        )
        s.add(dangling)
        s.commit()
        dangling_id = dangling.id

    svc = _service(sf, spool, http, when)
    summary = svc.run_for_portal(portal, mode="full")

    assert summary.run_id == dangling_id
    assert summary.enqueued == 2  # 1 pre-existing (acme) + 1 new (globex)
    assert [c[0] for c in http.calls] == ["https://api.ashbyhq.com/posting-api/job-board/globex"]
    with sf() as s:
        run = s.scalar(select(IngestionRun))
        assert run.status == "completed"
        assert run.resume_state is None


_PAGED_ATS_YAML = """
version: 1
portals:
  - id: ashby-paged
    name: Ashby Paged
    base_url: https://api.ashbyhq.com
    default_driver: json_api
    ats:
      system: ashby
    discovery:
      start_urls: ["/posting-api/job-board/{site}?page=1"]
      items_path: "$"
      external_id_path: "id"
      listing_url_path: "url"
      pagination:
        strategy: page_param
        url_template: "/posting-api/job-board/{site}?page={page}"
        start_page: 2
    scraping:
      driver: json_api
      input: remote
      detail_url_template: "/posting-api/job-board/{site}/{external_id}"
      fields: { title: "text" }
"""


def test_ats_slug_index_survives_mid_company_page_commits(tmp_path, monkeypatch):
    """Regression for the bug found in Task 5 self-review: `_enqueue`'s full
    resume_state replacement must not drop `ats_slug_index` when a company
    being discovered commits its *own* second (or later) page.

    ``acme`` (slug index 0) finishes in a single page. ``globex`` (slug
    index 1) spans two pages; `_enqueue` is made to raise right after
    globex's *second* page would commit — a kill strictly inside one
    company's own pagination walk, not at a company boundary (that boundary
    case is already covered by `test_ats_resume_skips_already_completed_company_slugs`).

    Without the fix, globex's second-page resume payload carries only
    `start_url_index`/`next_url` and the prior `{"ats_slug_index": 1}`
    written between companies would already have been overwritten by
    globex's own first-page commit — so this assertion on `ats_slug_index`
    is the one that catches the regression; it passes even pre-fix if only
    checked after the *first* page of a company, which is why the kill must
    land on the *second* page.
    """
    sf = _sf()
    when = datetime(2026, 7, 1, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _PAGED_ATS_YAML)
    with sf() as s:
        s.add_all(
            [
                canonical.Company(
                    name_canonical="acme",
                    display_name="Acme",
                    match_key="acme",
                    ats_portal="ashby",
                    ats_slug="acme",
                ),
                canonical.Company(
                    name_canonical="globex",
                    display_name="Globex",
                    match_key="globex",
                    ats_portal="ashby",
                    ats_slug="globex",
                ),
            ]
        )
        s.commit()
    http = FakeHttpClient()
    http.register_json(
        "https://api.ashbyhq.com/posting-api/job-board/acme?page=1",
        [{"id": "a1", "url": "https://x/a1"}],
    )
    http.register_json(
        "https://api.ashbyhq.com/posting-api/job-board/acme?page=2",
        [],
    )
    http.register_json(
        "https://api.ashbyhq.com/posting-api/job-board/globex?page=1",
        [{"id": "g1", "url": "https://x/g1"}],
    )
    http.register_json(
        "https://api.ashbyhq.com/posting-api/job-board/globex?page=2",
        [{"id": "g2", "url": "https://x/g2"}],
    )
    # Terminator for globex: with the page_index fix, resuming mid-company
    # continues past page 2 to page 3 instead of halting after exactly one
    # recovered page.
    http.register_json(
        "https://api.ashbyhq.com/posting-api/job-board/globex?page=3",
        [],
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    svc = _service(sf, spool, http, when)

    real_enqueue = svc._enqueue
    call_n = [0]

    def _boom(*args, **kwargs):
        call_n[0] += 1
        # Call #1 = acme page 1. Call #2 = acme page 2 (empty pages fire
        # too, for per-page stats). Call #3 = globex page 1. Call #4 =
        # globex page 2 — the in-progress company's *own second* page,
        # not a company boundary.
        if call_n[0] == 4:
            raise RuntimeError("killed mid-company, mid-page")
        return real_enqueue(*args, **kwargs)

    monkeypatch.setattr(svc, "_enqueue", _boom)

    with pytest.raises(RuntimeError, match="killed mid-company, mid-page"):
        svc.run_for_portal(portal, mode="full")

    with sf() as s:
        run = s.scalar(select(IngestionRun))
        assert run.status == "failed"
        assert run.listings_enqueued == 2  # acme's 1 + globex page 1's 1
        assert run.resume_state == {
            "start_url_index": 0,
            "next_url": "https://api.ashbyhq.com/posting-api/job-board/globex?page=2",
            "page_index": 1,
            "ats_slug_index": 1,
        }
        run_id = run.id
        # A real hard kill never reaches `_fail_run` — the row is left
        # dangling with status="running" and this same resume_state. Restore
        # that to exercise the actual resume path, the same way
        # `test_ats_resume_skips_already_completed_company_slugs` seeds a
        # dangling row directly rather than driving it through a failure.
        run.status = "running"
        s.commit()

    # Stronger proof: resuming must continue globex's own pagination from
    # page 2 through to its terminator (page 3) — never re-fetching acme or
    # globex's already-committed page 1, and never stopping dead after just
    # one recovered page — landing on the correct final totals with no
    # double-counting. This is the ATS-path counterpart of the page_index
    # fix proven by `test_resume_reuses_dangling_running_row_...` for the
    # non-ATS case.
    calls_before_resume = len(http.calls)
    summary = svc.run_for_portal(portal, mode="full")
    resumed_calls = [c[0] for c in http.calls[calls_before_resume:]]
    assert resumed_calls == [
        "https://api.ashbyhq.com/posting-api/job-board/globex?page=2",
        "https://api.ashbyhq.com/posting-api/job-board/globex?page=3",
    ]
    assert summary.run_id == run_id
    assert summary.discovered == 3  # acme's 1 + globex's 2 (page 3 is empty)
    assert summary.enqueued == 3
    with sf() as s:
        run = s.scalar(select(IngestionRun))
        assert run.status == "completed"
        jobs = s.scalars(select(ScrapeJob)).all()
        assert len(jobs) == 3


_GH_YAML = """
version: 1
portals:
  - id: greenhouse
    name: Greenhouse
    base_url: https://boards-api.greenhouse.io
    default_driver: json_api
    ats:
      system: greenhouse
    discovery:
      start_urls: ["/v1/boards/{site}/jobs"]
      items_path: "jobs"
      external_id_path: "id"
      listing_url_path: "absolute_url"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "id" }
      fields: { title: "title" }
"""


def test_greenhouse_namespaces_colliding_external_ids(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _GH_YAML)
    with sf() as s:
        s.add_all(
            [
                canonical.Company(
                    name_canonical="acme",
                    display_name="Acme",
                    match_key="acme",
                    ats_portal="greenhouse",
                    ats_slug="acme",
                ),
                canonical.Company(
                    name_canonical="globex",
                    display_name="Globex",
                    match_key="globex",
                    ats_portal="greenhouse",
                    ats_slug="globex",
                ),
            ]
        )
        s.commit()
    http = FakeHttpClient()
    # Same numeric id 100 on both boards — would collide without namespacing.
    http.register_json(
        "https://boards-api.greenhouse.io/v1/boards/acme/jobs",
        {"jobs": [{"id": 100, "absolute_url": "https://x/acme/100", "title": "A"}]},
    )
    http.register_json(
        "https://boards-api.greenhouse.io/v1/boards/globex/jobs",
        {"jobs": [{"id": 100, "absolute_url": "https://x/globex/100", "title": "G"}]},
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2  # both kept; ids namespaced by slug
    with sf() as s:
        refs = s.scalars(select(SourceListingRef.external_id)).all()
        assert set(refs) == {"acme:100", "globex:100"}
        jobs = s.scalars(select(ScrapeJob)).all()
        # The spool part still contains the RAW id (select_part used raw "100").
        for j in jobs:
            assert b"100" in spool.open_part(j.input_ref)


_RECRUITEE_YAML = """
version: 1
portals:
  - id: recruitee
    name: Recruitee
    base_url: https://{site}.recruitee.com
    default_driver: json_api
    ats:
      system: recruitee
    discovery:
      start_urls: ["/api/offers/"]
      items_path: "offers"
      external_id_path: "slug"
      listing_url_path: "careers_url"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "offers", id_path: "slug" }
      fields: { title: "title" }
"""

_WORKABLE_YAML = """
version: 1
portals:
  - id: workable
    name: Workable
    base_url: https://apply.workable.com
    default_driver: json_api
    ats:
      system: workable
    discovery:
      start_urls: ["/api/v1/widget/accounts/{site}"]
      items_path: "jobs"
      external_id_path: "shortcode"
      listing_url_path: "url"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "shortcode" }
      fields: { title: "title" }
"""


@pytest.mark.parametrize(
    "system,yaml_text,url_for,external_id,id_field",
    [
        (
            "recruitee",
            _RECRUITEE_YAML,
            lambda slug: f"https://{slug}.recruitee.com/api/offers/",
            "engineer",
            "slug",
        ),
        (
            "workable",
            _WORKABLE_YAML,
            lambda slug: f"https://apply.workable.com/api/v1/widget/accounts/{slug}",
            "ENG001",
            "shortcode",
        ),
    ],
)
def test_per_account_ats_namespaces_colliding_external_ids(
    tmp_path, system, yaml_text, url_for, external_id, id_field
):
    """recruitee slugs / workable shortcodes are per-account, not globally unique,
    so the same value on two boards must stay distinct under one ATS portal."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, yaml_text)
    with sf() as s:
        s.add_all(
            [
                canonical.Company(
                    name_canonical="acme",
                    display_name="Acme",
                    match_key="acme",
                    ats_portal=system,
                    ats_slug="acme",
                ),
                canonical.Company(
                    name_canonical="globex",
                    display_name="Globex",
                    match_key="globex",
                    ats_portal=system,
                    ats_slug="globex",
                ),
            ]
        )
        s.commit()
    http = FakeHttpClient()
    items_key = "offers" if system == "recruitee" else "jobs"
    for slug in ("acme", "globex"):
        http.register_json(
            url_for(slug),
            {
                items_key: [
                    {
                        id_field: external_id,
                        "careers_url": f"https://{slug}/x",
                        "url": f"https://{slug}/x",
                        "title": "T",
                    },
                ]
            },
        )
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2  # both kept; ids namespaced by slug
    with sf() as s:
        refs = s.scalars(select(SourceListingRef.external_id)).all()
        assert set(refs) == {f"acme:{external_id}", f"globex:{external_id}"}


def test_spool_parts_cleaned_up_on_outer_commit_failure(
    tmp_path: object, monkeypatch: object
) -> None:
    """When the outer DB commit in _enqueue fails, all written spool parts are deleted."""
    sf_real = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _FEED_YAML)  # type: ignore[arg-type]
    http = FakeHttpClient()
    http.register_json(
        "https://ashby.test/jobs",
        {
            "jobs": [
                {"id": "a", "url": "https://ashby.test/a", "title": "A"},
                {"id": "b", "url": "https://ashby.test/b", "title": "B"},
            ]
        },
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")

    deleted: list[str] = []
    real_delete = spool.delete_part
    monkeypatch.setattr(spool, "delete_part", lambda key: (deleted.append(key), real_delete(key)))

    # Session-factory call ordering inside run_for_portal:
    #   #1 — preamble: upsert portal + create IngestionRun
    #   #2 — _discover_one: load the open-jobs set once, before the walk starts
    #   #3 — _enqueue: write spool parts + job rows + outer commit  ← intercept here
    #   #4 — _fail_run: mark run failed (only reached when #3 raises)
    call_n = [0]
    real_sf_call = sf_real.__call__

    def _wrapped_sf():
        call_n[0] += 1
        session = real_sf_call()
        if call_n[0] == 3:

            def _boom():
                raise RuntimeError("db commit failed")

            session.commit = _boom
        return session

    svc = _service(_wrapped_sf, spool, http, when)

    with pytest.raises(RuntimeError, match="db commit failed"):
        svc.run_for_portal(portal, mode="full")

    assert len(deleted) == 2, f"expected 2 spool deletions, got {deleted}"
