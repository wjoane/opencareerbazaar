import json
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from opencareerbazaar_ingestion import (
    FakeHttpClient,
    FilesystemArtifactStore,
    FilesystemSpoolStore,
    HttpResponse,
    load_portal_config,
)
from app.db.base import Base
from app.models import (
    IngestionPortal,
    NormalizerJob,
    RawListingSnapshot,
    ScrapeJob,
    SourceListingRef,
)
from app.services.ingestion.scrape_worker import ScrapeWorkerService, _classify_error

_REMOTE_YAML = """
version: 1
portals:
  - id: lever-test
    name: Lever Test
    base_url: https://api.lever.co
    default_driver: json_api
    discovery: { start_urls: ["/board"], items_path: "$", external_id_path: "id", listing_url_path: "hostedUrl" }
    scraping:
      driver: json_api
      input: remote
      detail_url_template: "/v0/postings/lever/{external_id}?mode=json"
      fields: { title: "text" }
"""


def _sf():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys = ON")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


def _portal(tmp_path):
    p = tmp_path / "p.yml"
    p.write_text(_REMOTE_YAML, encoding="utf-8")
    return load_portal_config(p, env={}).portals[0]


def _seed_remote_job(sf, when, status="in_progress", locked_by="dispatcher"):
    """Seed a remote scrape job. Use locked_by='dispatcher' for run_one tests,
    locked_by=<worker_id> for direct _finalize_* tests."""
    with sf() as s:
        portal = IngestionPortal(portal_id="lever-test", name="Lever Test")
        s.add(portal)
        s.flush()
        ref = SourceListingRef(
            portal_uid=portal.id,
            external_id="a",
            canonical_url="https://jobs.lever.co/a",
            listing_url="https://jobs.lever.co/a",
        )
        s.add(ref)
        s.flush()
        job = ScrapeJob(
            portal_uid=portal.id,
            source_listing_ref_uid=ref.id,
            driver="json_api",
            status=status,
            kind="remote",
            input_ref="https://api.lever.co/v0/postings/lever/a?mode=json",
            lease_expires_at=when.replace(year=2030),
            locked_by=locked_by,
        )
        s.add(job)
        s.commit()
        return job.id, ref.id


def _worker(sf, store, spool, http, when, enqueue_normalization=None):
    return ScrapeWorkerService(
        session_factory=sf,
        http=http,
        store=store,
        spool=spool,
        clock=lambda: when,
        policy_factory=lambda portal, h: h,
        worker_id="w1",
        max_attempts=5,
        backoff_base=60,
        backoff_cap=3600,
        lease_seconds=600,
        enqueue_normalization=enqueue_normalization,
    )


def _run_remote_job(tmp_path, enqueue_normalization):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever/a?mode=json", {"id": "a", "text": "Engineer"}
    )
    _worker(
        sf,
        FilesystemArtifactStore(tmp_path / "raw"),
        FilesystemSpoolStore(tmp_path / "spool"),
        http,
        when,
        enqueue_normalization,
    ).run_one(job_id, _portal(tmp_path))
    return sf, job_id


def test_normalization_is_published_once_the_row_is_committed(tmp_path):
    published = []
    sf, _ = _run_remote_job(tmp_path, published.append)
    with sf() as s:
        assert published == [str(s.scalars(select(NormalizerJob)).one().id)]


def test_failed_publish_keeps_the_scrape_and_the_queued_row(tmp_path):
    def broker_down(_job_id):
        raise ConnectionError("broker down")

    sf, job_id = _run_remote_job(tmp_path, broker_down)
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "completed"
        assert s.scalars(select(NormalizerJob)).one().status == "queued"


def test_remote_job_completes_and_enqueues_normalizer(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, ref_id = _seed_remote_job(sf, when)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever/a?mode=json", {"id": "a", "text": "Engineer"}
    )
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, _portal(tmp_path))
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "completed"
        assert s.scalar(select(RawListingSnapshot))
        assert s.scalar(select(NormalizerJob))


def test_spool_job_reads_part_and_deletes_it(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    with sf() as s:
        portal = IngestionPortal(portal_id="lever-test", name="Lever Test")
        s.add(portal)
        s.flush()
        ref = SourceListingRef(
            portal_uid=portal.id,
            external_id="a",
            canonical_url="https://jobs.lever.co/a",
            listing_url="https://jobs.lever.co/a",
        )
        s.add(ref)
        s.flush()
        spool = FilesystemSpoolStore(tmp_path / "spool")
        spool.put_part(
            "lever-test/r/a.part",
            json.dumps({"id": "a", "title": "Eng"}).encode(),
            content_type="application/octet-stream",
        )
        job = ScrapeJob(
            portal_uid=portal.id,
            source_listing_ref_uid=ref.id,
            driver="json_api",
            status="in_progress",
            kind="spool",
            input_ref="lever-test/r/a.part",
            lease_expires_at=when.replace(year=2030),
            locked_by="dispatcher",
        )
        s.add(job)
        s.commit()
        job_id = job.id
    # feed_split portal config so map_part runs
    feed_yaml = _REMOTE_YAML.replace("input: remote", "input: feed_split").replace(
        'detail_url_template: "/v0/postings/lever/{external_id}?mode=json"',
        'detail_select: { items_path: "jobs", id_path: "id" }',
    )
    p = tmp_path / "f.yml"
    p.write_text(feed_yaml, encoding="utf-8")
    portal_cfg = load_portal_config(p, env={}).portals[0]
    store = FilesystemArtifactStore(tmp_path / "raw")
    _worker(sf, store, FilesystemSpoolStore(tmp_path / "spool"), FakeHttpClient(), when).run_one(
        job_id, portal_cfg
    )
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "completed"
    with pytest.raises(Exception):
        FilesystemSpoolStore(tmp_path / "spool").open_part("lever-test/r/a.part")  # deleted


def test_transient_failure_requeues_with_backoff(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, ref_id = _seed_remote_job(sf, when)
    http = FakeHttpClient()  # no registration → fetch raises → transient
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, _portal(tmp_path))
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        assert job.status == "queued"
        assert job.attempts == 1
        available = (
            job.available_at.replace(tzinfo=None) if job.available_at.tzinfo else job.available_at
        )
        assert available > when.replace(tzinfo=None)


def test_remote_job_honours_stored_input_ref_after_config_change(tmp_path):
    """Worker must fetch the queued input_ref URL even if detail_url_template changed."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when)
    # Simulate a portal config update: template now points at /v1/ instead of /v0/
    changed_yaml = _REMOTE_YAML.replace(
        'detail_url_template: "/v0/postings/lever/{external_id}?mode=json"',
        'detail_url_template: "/v1/postings/{external_id}"',
    )
    p = tmp_path / "changed.yml"
    p.write_text(changed_yaml, encoding="utf-8")
    portal_new = load_portal_config(p, env={}).portals[0]
    # Register a response only for the stored input_ref, NOT for the new template URL.
    # If the driver fetched from the new template it would get nothing → job would fail.
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever/a?mode=json", {"id": "a", "text": "Engineer"}
    )
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, portal_new)
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "completed"


def test_unchanged_hash_skips_artifact(tmp_path):
    """Second scrape with identical content must not write a new snapshot or normalizer job."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, ref_id = _seed_remote_job(sf, when)
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    portal = _portal(tmp_path)

    def _http() -> FakeHttpClient:
        h = FakeHttpClient()
        h.register_json(
            "https://api.lever.co/v0/postings/lever/a?mode=json", {"id": "a", "text": "Engineer"}
        )
        return h

    _worker(sf, store, spool, _http(), when).run_one(job_id, portal)
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "completed"

    # Seed a second open job for the same listing (first is now completed).
    with sf() as s:
        ref = s.get(SourceListingRef, ref_id)
        job2 = ScrapeJob(
            portal_uid=ref.portal_uid,
            source_listing_ref_uid=ref_id,
            driver="json_api",
            status="in_progress",
            kind="remote",
            input_ref="https://api.lever.co/v0/postings/lever/a?mode=json",
            lease_expires_at=when.replace(year=2030),
            locked_by="dispatcher",
        )
        s.add(job2)
        s.commit()
        job_id2 = job2.id

    _worker(sf, store, spool, _http(), when).run_one(job_id2, portal)
    with sf() as s:
        assert s.get(ScrapeJob, job_id2).status == "completed"
        snapshots = s.scalars(select(RawListingSnapshot)).all()
        assert len(snapshots) == 1  # no duplicate raw artifact for unchanged content
        assert s.scalar(select(NormalizerJob))  # original normalizer job still present


def test_permanent_http_error_fails_immediately(tmp_path):
    """A 403 error must fail the job immediately without consuming retry budget."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when, status="in_progress", locked_by="w1")
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    worker = _worker(sf, store, spool, FakeHttpClient(), when)
    worker._finalize_failure(job_id, "Client error '403 Forbidden' for url 'https://...'", 1)
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "failed"


def test_url_path_number_not_classified_as_permanent(tmp_path):
    """A transient error for a URL containing /4000 must not match HTTP 400."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when, status="in_progress", locked_by="w1")
    worker = _worker(
        sf,
        FilesystemArtifactStore(tmp_path / "raw"),
        FilesystemSpoolStore(tmp_path / "spool"),
        FakeHttpClient(),
        when,
    )
    worker._finalize_failure(job_id, "Connection reset for https://example.com/jobs/4000", 1)
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "queued"  # retried, not permanently failed


def test_rate_limit_429_is_not_permanent(tmp_path):
    """HTTP 429 Too Many Requests must be retried, not permanently failed."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when, status="in_progress", locked_by="w1")
    worker = _worker(
        sf,
        FilesystemArtifactStore(tmp_path / "raw"),
        FilesystemSpoolStore(tmp_path / "spool"),
        FakeHttpClient(),
        when,
    )
    worker._finalize_failure(job_id, "scrape failed: HTTP 429", 1)
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "queued"


def test_dead_letter_at_max_attempts(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, ref_id = _seed_remote_job(sf, when)
    with sf() as s:
        s.get(ScrapeJob, job_id).attempts = 4  # one below max=5
        s.commit()
    http = FakeHttpClient()
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, _portal(tmp_path))
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "failed"


def test_duplicate_celery_message_is_a_noop(tmp_path):
    """A second run_one call for a job already claimed by another worker must not re-process it."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when, status="in_progress", locked_by="another-worker")
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever/a?mode=json", {"id": "a", "text": "Engineer"}
    )
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, _portal(tmp_path))
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        assert job.status == "in_progress"  # untouched — our worker could not claim it
        assert job.locked_by == "another-worker"
        assert job.attempts == 0


def test_stale_worker_cannot_overwrite_reclaimed_job(tmp_path):
    """_finalize_failure must be a no-op when locked_by no longer matches the worker."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    # Dispatcher reclaimed the job (locked_by=None) while a stale worker tries to fail it.
    job_id, _ = _seed_remote_job(sf, when, status="in_progress", locked_by=None)
    worker = _worker(
        sf,
        FilesystemArtifactStore(tmp_path / "raw"),
        FilesystemSpoolStore(tmp_path / "spool"),
        FakeHttpClient(),
        when,
    )
    worker._finalize_failure(job_id, "transient error", 1)
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        assert job.status == "in_progress"  # stale write was rejected


def test_missing_spool_part_fails_immediately(tmp_path):
    """A spool job whose part file is absent must fail permanently without retrying."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    with sf() as s:
        portal = IngestionPortal(portal_id="lever-test", name="Lever Test")
        s.add(portal)
        s.flush()
        ref = SourceListingRef(
            portal_uid=portal.id,
            external_id="a",
            canonical_url="https://jobs.lever.co/a",
            listing_url="https://jobs.lever.co/a",
        )
        s.add(ref)
        s.flush()
        job = ScrapeJob(
            portal_uid=portal.id,
            source_listing_ref_uid=ref.id,
            driver="json_api",
            status="in_progress",
            kind="spool",
            input_ref="lever-test/missing/a.part",
            lease_expires_at=when.replace(year=2030),
            locked_by="dispatcher",
        )
        s.add(job)
        s.commit()
        job_id = job.id
    feed_yaml = _REMOTE_YAML.replace("input: remote", "input: feed_split").replace(
        'detail_url_template: "/v0/postings/lever/{external_id}?mode=json"',
        'detail_select: { items_path: "jobs", id_path: "id" }',
    )
    p = tmp_path / "f.yml"
    p.write_text(feed_yaml, encoding="utf-8")
    portal_cfg = load_portal_config(p, env={}).portals[0]
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")  # part was never written
    _worker(sf, store, spool, FakeHttpClient(), when).run_one(job_id, portal_cfg)
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == "failed"  # permanent, not retried


def test_json_decode_error_fails_immediately(tmp_path):
    """A JSON parse error from the API response must fail the job permanently."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when)
    http = FakeHttpClient()
    http.register(
        "https://api.lever.co/v0/postings/lever/a?mode=json",
        HttpResponse(
            status_code=200,
            final_url="https://api.lever.co/v0/postings/lever/a?mode=json",
            headers={},
            content=b"not valid json {{{",
        ),
    )
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, _portal(tmp_path))
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        assert job.status == "failed"  # permanent — retrying won't fix bad JSON
        assert "json decode error" in job.last_error.lower()


def test_expired_lease_claim_is_a_noop(tmp_path):
    """A Celery message arriving after the dispatcher lease expired must not process the job."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    # Seed a job whose lease expired one second ago; dispatcher hasn't reclaimed it yet.
    with sf() as s:
        portal = IngestionPortal(portal_id="lever-test", name="Lever Test")
        s.add(portal)
        s.flush()
        ref = SourceListingRef(
            portal_uid=portal.id,
            external_id="a",
            canonical_url="https://jobs.lever.co/a",
            listing_url="https://jobs.lever.co/a",
        )
        s.add(ref)
        s.flush()
        from datetime import timedelta

        job = ScrapeJob(
            portal_uid=portal.id,
            source_listing_ref_uid=ref.id,
            driver="json_api",
            status="in_progress",
            kind="remote",
            input_ref="https://api.lever.co/v0/postings/lever/a?mode=json",
            lease_expires_at=when - timedelta(seconds=1),  # expired
            locked_by="dispatcher",
        )
        s.add(job)
        s.commit()
        job_id = job.id
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever/a?mode=json", {"id": "a", "text": "Engineer"}
    )
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, _portal(tmp_path))
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        assert job.status == "in_progress"  # untouched — claim was rejected
        assert job.attempts == 0
        assert job.locked_by == "dispatcher"


def test_spool_json_decode_error_fails_permanently(tmp_path):
    """Invalid JSON in a spool part must fail the job permanently, not retry."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    with sf() as s:
        portal = IngestionPortal(portal_id="lever-test", name="Lever Test")
        s.add(portal)
        s.flush()
        ref = SourceListingRef(
            portal_uid=portal.id,
            external_id="a",
            canonical_url="https://jobs.lever.co/a",
            listing_url="https://jobs.lever.co/a",
        )
        s.add(ref)
        s.flush()
        spool = FilesystemSpoolStore(tmp_path / "spool")
        spool.put_part(
            "lever-test/r/a.part", b"not valid json {{{", content_type="application/octet-stream"
        )
        job = ScrapeJob(
            portal_uid=portal.id,
            source_listing_ref_uid=ref.id,
            driver="json_api",
            status="in_progress",
            kind="spool",
            input_ref="lever-test/r/a.part",
            lease_expires_at=when.replace(year=2030),
            locked_by="dispatcher",
        )
        s.add(job)
        s.commit()
        job_id = job.id
    feed_yaml = _REMOTE_YAML.replace("input: remote", "input: feed_split").replace(
        'detail_url_template: "/v0/postings/lever/{external_id}?mode=json"',
        'detail_select: { items_path: "jobs", id_path: "id" }',
    )
    p = tmp_path / "f.yml"
    p.write_text(feed_yaml, encoding="utf-8")
    portal_cfg = load_portal_config(p, env={}).portals[0]
    store = FilesystemArtifactStore(tmp_path / "raw")
    _worker(sf, store, FilesystemSpoolStore(tmp_path / "spool"), FakeHttpClient(), when).run_one(
        job_id, portal_cfg
    )
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        assert job.status == "failed"  # permanent — bad spool bytes won't change on retry
        assert "mapping error" in job.last_error.lower()


def test_unknown_driver_fails_permanently(tmp_path):
    """A job whose portal config names an unregistered driver must fail permanently."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when)
    # Build a portal config that references a driver not in the default registry.
    bad_driver_yaml = _REMOTE_YAML.replace("driver: json_api", "driver: nonexistent_driver")
    p = tmp_path / "bad.yml"
    p.write_text(bad_driver_yaml, encoding="utf-8")
    portal_cfg = load_portal_config(p, env={}).portals[0]
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, FakeHttpClient(), when).run_one(job_id, portal_cfg)
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        assert job.status == "failed"  # permanent — wrong driver is a config error
        assert "unknown driver" in job.last_error.lower()


def test_remote_field_map_type_error_fails_permanently(tmp_path):
    """A field-map TypeError from the remote driver must fail permanently, not retry."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when)
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever/a?mode=json", {"id": "a", "text": "Engineer"}
    )
    portal = _portal(tmp_path)
    # Inject an invalid field spec (int value → TypeError in apply_field_map).
    portal_bad = portal.model_copy(
        update={"scraping": portal.scraping.model_copy(update={"fields": {"title": 42}})}
    )
    store = FilesystemArtifactStore(tmp_path / "raw")
    spool = FilesystemSpoolStore(tmp_path / "spool")
    _worker(sf, store, spool, http, when).run_one(job_id, portal_bad)
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        assert job.status == "failed"  # permanent — bad field spec won't fix on retry
        assert "field mapping error" in job.last_error.lower()


# ---------------------------------------------------------------------------
# _classify_error unit tests
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "error,expected_gone,expected_permanent",
    [
        # HTTP gone codes → gone + permanent
        ("HTTP 404 Not Found", True, True),
        ("HTTP 410 Gone", True, True),
        # Other 4xx (except 429) → not gone, but permanent
        ("HTTP 403 Forbidden", False, True),
        ("HTTP 400 Bad Request", False, True),
        ("HTTP 422 Unprocessable", False, True),
        # 429 → transient (not permanent, not gone)
        ("HTTP 429 Too Many Requests", False, False),
        # 5xx → transient
        ("HTTP 500 Internal Server Error", False, False),
        ("HTTP 503 Service Unavailable", False, False),
        # Spool/parse errors → permanent via pattern match, not HTTP
        ("spool part not found: lever/run/a.part", False, True),
        ("no cached feed for listing 'x'", False, True),
        # Unknown / non-HTTP errors → transient
        ("Connection reset by peer", False, False),
        ("timeout reading response", False, False),
    ],
)
def test_classify_error(error: str, expected_gone: bool, expected_permanent: bool) -> None:
    gone, permanent = _classify_error(error)
    assert gone == expected_gone
    assert permanent == expected_permanent


_ATS_YAML = """
version: 1
portals:
  - id: lever-test
    name: Lever
    base_url: https://api.lever.co
    default_driver: json_api
    ats: { system: lever }
    discovery: { start_urls: ["/v0/postings/{site}"], items_path: "$", external_id_path: "id", listing_url_path: "hostedUrl" }
    scraping:
      driver: json_api
      input: remote
      detail_url_template: "/v0/postings/{site}/{external_id}"
      fields: { title: "text", company: { literal: "{site}" } }
"""


def test_ats_job_is_mapped_with_the_board_it_came_from(tmp_path):
    """Without the board's slug every ATS job was stored for a company "{site}"."""
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when)
    with sf() as s:
        s.get(ScrapeJob, job_id).ats_slug = "acme"
        s.commit()
    config = tmp_path / "p.yml"
    config.write_text(_ATS_YAML, encoding="utf-8")
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/lever/a?mode=json", {"id": "a", "text": "Engineer"}
    )
    store = FilesystemArtifactStore(tmp_path / "raw")
    _worker(sf, store, FilesystemSpoolStore(tmp_path / "spool"), http, when).run_one(
        job_id, load_portal_config(config, env={}).portals[0]
    )
    with sf() as s:
        key = s.scalar(select(RawListingSnapshot.storage_key))
    assert store.get(key).raw["company"] == "acme"


_ENRICHED_YAML = """
version: 1
portals:
  - id: lever-test
    name: Feed with short ads
    base_url: https://api.example.com
    default_driver: json_api
    discovery: { start_urls: ["/jobs"], items_path: "$", external_id_path: "id", listing_url_path: "url" }
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "$", id_path: "id" }
      enrich_url_template: "/ad?id={external_id}"
      fields: { title: "title", description: "detail.text" }
"""


@pytest.mark.parametrize(("status", "job_status"), [(200, "completed"), (503, "queued")])
def test_feed_job_is_completed_from_its_detail_endpoint(tmp_path, status, job_status):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    job_id, _ = _seed_remote_job(sf, when)
    spool = FilesystemSpoolStore(tmp_path / "spool")
    spool.put_part("p/a.part", b'{"id": "a", "title": "Engineer"}', content_type="text/plain")
    with sf() as s:
        job = s.get(ScrapeJob, job_id)
        job.kind, job.input_ref = "spool", "p/a.part"
        s.commit()
    config = tmp_path / "p.yml"
    config.write_text(_ENRICHED_YAML, encoding="utf-8")
    url = "https://api.example.com/ad?id=a"
    http = FakeHttpClient()
    http.register(url, HttpResponse(status, url, {}, b'{"text": "The full ad"}'))
    store = FilesystemArtifactStore(tmp_path / "raw")
    _worker(sf, store, spool, http, when).run_one(
        job_id, load_portal_config(config, env={}).portals[0]
    )
    with sf() as s:
        assert s.get(ScrapeJob, job_id).status == job_status
        key = s.scalar(select(RawListingSnapshot.storage_key))
    if status == 200:
        assert store.get(key).raw == {"title": "Engineer", "description": "The full ad"}
