"""normalize_listing wires together pipeline + service."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from _support import configure_sqlite_savepoints

from app.db.base import Base
from app.models import canonical, ingestion as ing
from app.workers.normalization_tasks import normalize_listing_callable
from opencareerbazaar_ingestion import (
    FilesystemArtifactStore,
    HttpEnvelope,
    RawScrapeResult,
    SourceTrace,
)
from opencareerbazaar_normalization import (
    NormalizationStatus,
    NormalizedCompany,
    NormalizedJobVersion,
)


def _config_path() -> Path:
    """Locate config/portals.example.yml from either layout.

    Local repo layout:    .../apps/api/tests → repo_root/config/...
    Container layout:     /app/tests → /app/config/...

    Walking ``Path.parents`` lazily avoids evaluating indices that don't
    exist in the shallower container layout (``/app/tests`` has only
    three parents), where eager indexing previously raised IndexError
    before any candidate could be probed.
    """
    here = Path(__file__).resolve()
    tried: list[str] = []
    for parent in here.parents:
        candidate = parent / "config" / "portals.example.yml"
        tried.append(str(candidate))
        if candidate.exists():
            return candidate
    raise RuntimeError(f"Could not locate config/portals.example.yml; tried: {tried}")


CONFIG_PATH = _config_path()


@pytest.fixture()
def session(tmp_path):
    eng = configure_sqlite_savepoints(create_engine(f"sqlite:///{tmp_path}/db.sqlite"))
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    yield Local
    eng.dispose()


@pytest.fixture()
def artifact_store(tmp_path):
    root = tmp_path / "artifacts"
    root.mkdir()
    return FilesystemArtifactStore(root)


def _put_raw(store: FilesystemArtifactStore) -> str:
    """Write a Lever-shaped envelope and return its storage_key."""
    result = RawScrapeResult(
        portal_id="lever-palantir",
        listing_url="https://jobs.lever.co/palantir/abc",
        canonical_url="https://jobs.lever.co/palantir/abc",
        external_id="abc",
        driver="json_api",
        fetched_at=datetime(2026, 5, 16, 13, 8, 12, tzinfo=timezone.utc),
        http=HttpEnvelope(status_code=200, final_url="https://jobs.lever.co/palantir/abc"),
        content_hash="sha256:abc",
        raw={
            "title": "Senior Engineer",
            "company": "Palantir",
            "description_html": "<p>Hi</p>",
            "apply_url": "https://x/apply",
            "location": "Seattle, WA",
            "commitment": "Full-time",
            "posted_at": 1776177179312,
        },
        source_trace=SourceTrace(),
    )
    return store.put(result).storage_key


def _make_nv(content_hash: str = "sha256:abc") -> NormalizedJobVersion:
    """Create a deterministic normalized listing for task-level tests."""
    return NormalizedJobVersion(
        portal_id="lever-palantir",
        external_id="abc",
        canonical_url="https://jobs.lever.co/palantir/abc",
        content_hash=content_hash,
        normalizer_version="0.1.0",
        normalization_status=NormalizationStatus.COMPLETED,
        normalized_at=datetime.now(tz=timezone.utc),
        title="Senior Engineer",
        description_markdown="hello",
        source_url="https://jobs.lever.co/palantir/abc",
        company=NormalizedCompany(name="Palantir"),
        fingerprint_hash="sha256:fp",
        fingerprint_loose="sha256:lp",
        extraction_metadata={"title": {"strategy": "jsonpath"}},
    )


def _seed(session_factory, *, storage_key: str) -> tuple[uuid.UUID, uuid.UUID]:
    with session_factory() as s:
        portal = ing.IngestionPortal(portal_id="lever-palantir", name="Lever Palantir")
        s.add(portal)
        s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id="abc",
            canonical_url="https://x/abc",
            listing_url="https://x/abc",
        )
        s.add(listing)
        s.flush()
        snap = ing.RawListingSnapshot(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            driver="json_api",
            storage_key=storage_key,
            content_hash="sha256:abc",
            fetched_at=datetime.now(tz=timezone.utc),
        )
        s.add(snap)
        s.flush()
        norm_job = ing.NormalizerJob(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snap.id,
        )
        s.add(norm_job)
        s.commit()
        return norm_job.id, snap.id


def test_skips_when_ats_detected(session, artifact_store, monkeypatch) -> None:
    """A listing whose detection result is 'skip' is marked skipped with no version."""
    from app.services.normalization.ats_detection import AtsDetectionResult
    import app.workers.normalization_tasks as nt

    monkeypatch.setattr(
        nt,
        "_ats_detection_for",
        lambda *_, **__: AtsDetectionResult(
            skipped=True,
            reason="ATS link detected",
            ats_system="ashby",
            ats_slug="Deel",
        ),
    )
    storage_key = _put_raw(artifact_store)
    norm_job_id, _ = _seed(session, storage_key=storage_key)

    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=session,
        artifact_store=artifact_store,
        config_path=CONFIG_PATH,
        normalizer_version="0.1.0",
    )

    with session() as s:
        job = s.get(ing.NormalizerJob, norm_job_id)
        assert job.status == "skipped"
        assert s.scalars(select(canonical.JobVersion)).all() == []


def test_callable_persists_and_marks_job_completed(session, artifact_store, monkeypatch) -> None:
    storage_key = _put_raw(artifact_store)
    norm_job_id, _ = _seed(session, storage_key=storage_key)

    import app.workers.normalization_tasks as nt

    monkeypatch.setattr(nt, "_run_normalization_pipeline", lambda **_: _make_nv())

    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=session,
        artifact_store=artifact_store,
        config_path=CONFIG_PATH,
        normalizer_version="0.1.0",
        enqueue_dedup_task=False,
    )

    with session() as s:
        job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)).one()
        assert job.status == "completed"
        versions = s.scalars(select(canonical.JobVersion)).all()
        assert len(versions) == 1 and versions[0].title == "Senior Engineer"


def test_callable_rolls_back_and_records_failure_when_persist_fails(
    session, artifact_store, monkeypatch
) -> None:
    """Reproducer for the missing-rollback bug: persist failure must not crash
    the failure-update commit, and must not leave the company/job rows around
    from the failed transaction."""

    storage_key = _put_raw(artifact_store)
    norm_job_id, _ = _seed(session, storage_key=storage_key)

    from app.services.normalization import service as svc_mod

    def _boom(self, *, nv, normalizer_job_uid, raw_snapshot_uid, company):
        # Force a flush so a company row is pending in the transaction;
        # then raise to simulate a DBAPI error mid-persist.
        self._upsert_company(nv, company)
        self._s.flush()
        raise RuntimeError("simulated DBAPI failure")

    monkeypatch.setattr(svc_mod.NormalizationService, "persist", _boom)

    with pytest.raises(RuntimeError, match="simulated DBAPI failure"):
        normalize_listing_callable(
            normalizer_job_id=str(norm_job_id),
            session_factory=session,
            artifact_store=artifact_store,
            config_path=CONFIG_PATH,
            normalizer_version="0.1.0",
        )

    with session() as s:
        job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)).one()
        assert job.status == "failed"
        assert "simulated DBAPI failure" in (job.last_error or "")
        # Bookkeeping committed before the work so attempts shows the run,
        # even though the run failed mid-persist.
        assert job.attempts == 1
        # The rollback must have undone the company row from the failed
        # transaction; only the failure update on norm_job should survive.
        assert s.scalars(select(canonical.Company)).all() == []


def test_pre_persist_failure_marks_job_failed_and_reraises(
    session, artifact_store, monkeypatch
) -> None:
    """Failures BEFORE persist (artifact-store miss, pipeline error) must
    still land the NormalizerJob in failed state with last_error and an
    incremented attempt counter. Previously these would leave the job in
    'in_progress' or 'queued' indefinitely."""

    storage_key = _put_raw(artifact_store)
    norm_job_id, _ = _seed(session, storage_key=storage_key)

    def _boom_get(self, storage_key):  # noqa: ARG001
        raise RuntimeError("artifact store unavailable")

    monkeypatch.setattr(FilesystemArtifactStore, "get", _boom_get)

    with pytest.raises(RuntimeError, match="artifact store unavailable"):
        normalize_listing_callable(
            normalizer_job_id=str(norm_job_id),
            session_factory=session,
            artifact_store=artifact_store,
            config_path=CONFIG_PATH,
            normalizer_version="0.1.0",
        )

    with session() as s:
        job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)).one()
        assert job.status == "failed"
        assert "artifact store unavailable" in (job.last_error or "")
        assert job.attempts == 1
        assert job.completed_at is not None


def test_unreadable_config_file_marks_failed_and_reraises(
    session, artifact_store, tmp_path
) -> None:
    """A NormalizerJob whose config file is missing/unreadable must still
    transition to failed with last_error and an incremented attempt
    counter. Previously the config load happened before bookkeeping, so
    the job stayed in ``queued`` indefinitely on a config-file outage."""

    storage_key = _put_raw(artifact_store)
    norm_job_id, _ = _seed(session, storage_key=storage_key)

    missing_config = tmp_path / "does_not_exist.yml"

    with pytest.raises(Exception):
        normalize_listing_callable(
            normalizer_job_id=str(norm_job_id),
            session_factory=session,
            artifact_store=artifact_store,
            config_path=missing_config,
            normalizer_version="0.1.0",
        )

    with session() as s:
        job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)).one()
        assert job.status == "failed"
        assert job.last_error is not None
        assert job.attempts == 1
        assert job.completed_at is not None


def test_successful_retry_clears_stale_last_error(session, artifact_store, monkeypatch) -> None:
    """If a previous attempt failed and left ``last_error`` /
    ``completed_at`` set, a successful retry must clear them so the
    audit record reflects the final state, not the older failure."""

    storage_key = _put_raw(artifact_store)
    norm_job_id, _ = _seed(session, storage_key=storage_key)

    with session() as s:
        job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)).one()
        job.status = "failed"
        job.last_error = "old transient error"
        job.completed_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        job.attempts = 1
        s.commit()

    import app.workers.normalization_tasks as nt

    monkeypatch.setattr(nt, "_run_normalization_pipeline", lambda **_: _make_nv())

    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=session,
        artifact_store=artifact_store,
        config_path=CONFIG_PATH,
        normalizer_version="0.1.0",
        enqueue_dedup_task=False,
    )

    with session() as s:
        job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)).one()
        assert job.status == "completed"
        assert job.last_error is None
        assert job.attempts == 2
        assert job.completed_at is not None
        assert job.completed_at.replace(tzinfo=timezone.utc) > datetime(
            2026, 1, 1, tzinfo=timezone.utc
        )


def test_missing_portal_config_marks_failed_without_reraise(session, artifact_store) -> None:
    """A NormalizerJob pointing at a portal absent from the config file is
    a permanent error: we record it as failed but DON'T re-raise — Celery
    autoretry would just burn the retry budget on a config bug."""

    storage_key = _put_raw(artifact_store)
    # Seed a job whose portal has no entry in portals.example.yml.
    with session() as s:
        portal = ing.IngestionPortal(portal_id="not-in-config", name="x")
        s.add(portal)
        s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id="abc",
            canonical_url="https://x/abc",
            listing_url="https://x/abc",
        )
        s.add(listing)
        s.flush()
        snap = ing.RawListingSnapshot(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            driver="json_api",
            storage_key=storage_key,
            content_hash="sha256:abc",
            fetched_at=datetime.now(tz=timezone.utc),
        )
        s.add(snap)
        s.flush()
        norm_job = ing.NormalizerJob(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snap.id,
        )
        s.add(norm_job)
        s.commit()
        norm_job_id = norm_job.id

    # Must not raise — this is a permanent error class.
    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=session,
        artifact_store=artifact_store,
        config_path=CONFIG_PATH,
        normalizer_version="0.1.0",
    )

    with session() as s:
        job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)).one()
        assert job.status == "failed"
        assert "not-in-config" in (job.last_error or "")
        assert job.attempts == 1


def test_normalize_creates_dedup_job_and_skips_enqueue(session, artifact_store, monkeypatch):
    storage_key = _put_raw(artifact_store)
    norm_job_id, _ = _seed(session, storage_key=storage_key)

    import app.workers.normalization_tasks as nt

    monkeypatch.setattr(nt, "_run_normalization_pipeline", lambda **_: _make_nv())

    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=session,
        artifact_store=artifact_store,
        config_path=CONFIG_PATH,
        normalizer_version="0.1.0",
        enqueue_dedup_task=False,
    )

    with session() as s:
        from app.models import cluster as cluster_models, enhancement as enh_models

        # M21: normalization hands off straight to dedup.
        assert s.scalars(select(cluster_models.DedupJob)).one() is not None
        assert s.scalars(select(enh_models.EnhancerJob)).all() == []


def test_every_line_of_a_listing_is_logged_under_its_portal(
    session, artifact_store, log_records
) -> None:
    storage_key = _put_raw(artifact_store)
    norm_job_id, _ = _seed(session, storage_key=storage_key)

    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=session,
        artifact_store=artifact_store,
        config_path=CONFIG_PATH,
        enqueue_dedup_task=False,
    )

    lines = [r for r in log_records if r.component == "normalization"]
    assert {"field extraction attempt", "job version persisted"} <= {r.message for r in lines}
    assert {r.domain for r in lines} == {"lever-palantir"}


def test_ats_job_belongs_to_the_company_registered_for_its_board(
    session, artifact_store, tmp_path
) -> None:
    """The board returns only its slug; the job still joins the known company."""
    config = tmp_path / "portals.yml"
    config.write_text(
        """
version: 1
portals:
  - id: lever-palantir
    name: Lever
    base_url: https://api.lever.co
    default_driver: json_api
    ats: { system: lever }
    discovery: { start_urls: ["/v0/postings/{site}"], external_id_path: id, listing_url_path: url }
    scraping: { driver: json_api, detail_url_template: "/{external_id}", fields: { title: text } }
    normalization:
      fields:
        title: [{ strategy: jsonpath, path: raw.title }]
        company_name: [{ strategy: jsonpath, path: raw.company }]
""",
        encoding="utf-8",
    )
    norm_job_id, snap_id = _seed(session, storage_key=_put_raw(artifact_store))
    with session() as s:
        snap = s.get(ing.RawListingSnapshot, snap_id)
        scrape_job = ing.ScrapeJob(
            portal_uid=snap.portal_uid,
            source_listing_ref_uid=snap.source_listing_ref_uid,
            driver="json_api",
            status="completed",
            input_ref="x",
            ats_slug="pltr-board",
        )
        owner = canonical.Company(
            name_canonical="palantir technologies",
            display_name="Palantir Technologies",
            match_key="palantir technologies",
            ats_portal="lever",
            ats_slug="pltr-board",
        )
        s.add_all([scrape_job, owner])
        s.flush()
        snap.scrape_job_uid = scrape_job.id
        owner_id = owner.id
        s.commit()

    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=session,
        artifact_store=artifact_store,
        config_path=config,
        enqueue_dedup_task=False,
    )

    with session() as s:
        assert s.scalar(select(canonical.Job.company_id)) == owner_id
        assert s.scalars(select(canonical.Company)).one().display_name == "Palantir Technologies"
