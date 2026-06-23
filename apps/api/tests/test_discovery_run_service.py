import uuid
from datetime import datetime, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import pytest

from _support import configure_sqlite_savepoints

from jobfitengine_ingestion import FakeHttpClient, FilesystemSpoolStore, load_portal_config
from jobfitengine_ingestion.contracts import DiscoveredListing
from jobfitengine_ingestion.http import HttpResponse
from app.db.base import Base
from app.models import IngestionRun, ScrapeJob, SourceListingRef
from app.models import canonical
from app.services.ingestion.discovery_run import DiscoveryRunService, _safe

_REMOTE_YAML = """
version: 1
portals:
  - id: lever-test
    name: Lever Test
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      full:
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

_FEED_YAML = """
version: 1
portals:
  - id: ashby-test
    name: Ashby Test
    base_url: https://ashby.test
    default_driver: json_api
    discovery:
      full:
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
        create_engine("sqlite+pysqlite:///:memory:", future=True,
                      connect_args={"check_same_thread": False}, poolclass=StaticPool)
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
        session_factory=sf, http=http, spool=spool,
        clock=lambda: when, policy_factory=lambda portal, h: h,
    )


def test_remote_discovery_enqueues_one_job_per_listing(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json",
                       [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"},
                        {"id": "b", "hostedUrl": "https://jobs.lever.co/b"}])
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
    http.register_json("https://ashby.test/jobs",
                       {"jobs": [{"id": "a", "url": "https://ashby.test/a", "title": "A"},
                                 {"id": "b", "url": "https://ashby.test/b", "title": "B"}]})
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert {j.kind for j in jobs} == {"spool"}
        for j in jobs:
            part = spool.open_part(j.input_ref)   # spooled, readable
            assert b'"id"' in part


def test_enqueue_failure_marks_run_failed(tmp_path, monkeypatch):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _REMOTE_YAML)
    http = FakeHttpClient()
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json",
                       [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"}])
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
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json",
                       [{"id": "a", "hostedUrl": "https://jobs.lever.co/a"}])
    spool = FilesystemSpoolStore(tmp_path / "spool")
    svc = _service(sf, spool, http, when)
    svc.run_for_portal(portal, mode="full")
    second = svc.run_for_portal(portal, mode="full")
    assert second.enqueued == 0  # existing open job blocks a duplicate
    with sf() as s:
        assert len(s.scalars(select(ScrapeJob)).all()) == 1


# ---------------------------------------------------------------------------
# _safe unit tests
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("value,expected", [
    ("abc-123_DEF", "abc-123_DEF"),            # already safe
    ("hello world", "hello_world"),             # space replaced
    ("job/listing.json", "job_listing_json"),   # slashes and dots replaced
    ("", "unknown"),                            # empty → fallback sentinel
    ("!!!###", "______"),                       # all-unsafe chars → underscores (non-empty)
])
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
    return HttpResponse(status_code=200, final_url="https://example.com/feed",
                        headers={}, content=content)


def test_feed_bytes_for_returns_content_bytes() -> None:
    listing = _listing("x", "https://example.com/feed")
    result = DiscoveryRunService._feed_bytes_for(listing, {"https://example.com/feed": _resp(b'{"id":"x"}')})
    assert result == b'{"id":"x"}'


def test_feed_bytes_for_falls_back_to_first_cache_entry() -> None:
    listing = _listing("y", "https://example.com/other-page")
    result = DiscoveryRunService._feed_bytes_for(listing, {"https://example.com/feed": _resp(b"fallback")})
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
    abs_portal = portal.model_copy(update={
        "scraping": portal.scraping.model_copy(
            update={"detail_url_template": "https://other.example.com/jobs/{external_id}"}
        )
    })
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
      full:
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
        s.add_all([
            canonical.Company(name_canonical="acme", display_name="Acme",
                              match_key="acme", ats_portal="ashby", ats_slug="acme"),
            canonical.Company(name_canonical="globex", display_name="Globex",
                              match_key="globex", ats_portal="ashby", ats_slug="globex"),
        ])
        s.commit()
    http = FakeHttpClient()
    http.register_json("https://api.ashbyhq.com/posting-api/job-board/acme",
                       {"jobs": [{"id": "a1", "url": "https://x/a1", "title": "A1"}]})
    http.register_json("https://api.ashbyhq.com/posting-api/job-board/globex",
                       {"jobs": [{"id": "g1", "url": "https://x/g1", "title": "G1"}]})
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert len(jobs) == 2
        assert len({j.portal_uid for j in jobs}) == 1  # one ashby IngestionPortal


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
      full:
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
        s.add_all([
            canonical.Company(name_canonical="acme", display_name="Acme",
                              match_key="acme", ats_portal="greenhouse", ats_slug="acme"),
            canonical.Company(name_canonical="globex", display_name="Globex",
                              match_key="globex", ats_portal="greenhouse", ats_slug="globex"),
        ])
        s.commit()
    http = FakeHttpClient()
    # Same numeric id 100 on both boards — would collide without namespacing.
    http.register_json("https://boards-api.greenhouse.io/v1/boards/acme/jobs",
                       {"jobs": [{"id": 100, "absolute_url": "https://x/acme/100", "title": "A"}]})
    http.register_json("https://boards-api.greenhouse.io/v1/boards/globex/jobs",
                       {"jobs": [{"id": 100, "absolute_url": "https://x/globex/100", "title": "G"}]})
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2  # both kept; ids namespaced by slug
    with sf() as s:
        refs = s.scalars(select(SourceListingRef.external_id)).all()
        assert set(refs) == {"acme:100", "globex:100"}
        jobs = s.scalars(select(ScrapeJob)).all()
        # The spool part still contains the RAW id (select_part used raw "100").
        for j in jobs:
            assert b'100' in spool.open_part(j.input_ref)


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
      full:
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
      full:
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


@pytest.mark.parametrize("system,yaml_text,url_for,external_id,id_field", [
    ("recruitee", _RECRUITEE_YAML,
     lambda slug: f"https://{slug}.recruitee.com/api/offers/", "engineer", "slug"),
    ("workable", _WORKABLE_YAML,
     lambda slug: f"https://apply.workable.com/api/v1/widget/accounts/{slug}",
     "ENG001", "shortcode"),
])
def test_per_account_ats_namespaces_colliding_external_ids(
    tmp_path, system, yaml_text, url_for, external_id, id_field
):
    """recruitee slugs / workable shortcodes are per-account, not globally unique,
    so the same value on two boards must stay distinct under one ATS portal."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, yaml_text)
    with sf() as s:
        s.add_all([
            canonical.Company(name_canonical="acme", display_name="Acme",
                              match_key="acme", ats_portal=system, ats_slug="acme"),
            canonical.Company(name_canonical="globex", display_name="Globex",
                              match_key="globex", ats_portal=system, ats_slug="globex"),
        ])
        s.commit()
    http = FakeHttpClient()
    items_key = "offers" if system == "recruitee" else "jobs"
    for slug in ("acme", "globex"):
        http.register_json(url_for(slug), {items_key: [
            {id_field: external_id, "careers_url": f"https://{slug}/x",
             "url": f"https://{slug}/x", "title": "T"},
        ]})
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2  # both kept; ids namespaced by slug
    with sf() as s:
        refs = s.scalars(select(SourceListingRef.external_id)).all()
        assert set(refs) == {f"acme:{external_id}", f"globex:{external_id}"}


def test_spool_parts_cleaned_up_on_outer_commit_failure(tmp_path: object, monkeypatch: object) -> None:
    """When the outer DB commit in _enqueue fails, all written spool parts are deleted."""
    sf_real = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _FEED_YAML)  # type: ignore[arg-type]
    http = FakeHttpClient()
    http.register_json(
        "https://ashby.test/jobs",
        {"jobs": [
            {"id": "a", "url": "https://ashby.test/a", "title": "A"},
            {"id": "b", "url": "https://ashby.test/b", "title": "B"},
        ]},
    )
    spool = FilesystemSpoolStore(tmp_path / "spool")

    deleted: list[str] = []
    real_delete = spool.delete_part
    monkeypatch.setattr(spool, "delete_part", lambda key: (deleted.append(key), real_delete(key)))

    # Session-factory call ordering inside run_for_portal:
    #   #1 — preamble: upsert portal + create IngestionRun
    #   #2 — _enqueue: write spool parts + job rows + outer commit  ← intercept here
    #   #3 — _fail_run: mark run failed (only reached when #2 raises)
    call_n = [0]
    real_sf_call = sf_real.__call__

    def _wrapped_sf():
        call_n[0] += 1
        session = real_sf_call()
        if call_n[0] == 2:
            def _boom():
                raise RuntimeError("db commit failed")
            session.commit = _boom
        return session

    svc = _service(_wrapped_sf, spool, http, when)

    with pytest.raises(RuntimeError, match="db commit failed"):
        svc.run_for_portal(portal, mode="full")

    assert len(deleted) == 2, f"expected 2 spool deletions, got {deleted}"
