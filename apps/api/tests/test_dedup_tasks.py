"""Celery task wrapper for deduplication."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.workers.dedup_tasks import deduplicate_version_callable
from opencareerbazaar_deduplication import DedupJobStatus
from opencareerbazaar_normalization import NormalizationStatus


@pytest.fixture()
def session_factory() -> Iterator:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    SessionLocal = sessionmaker(bind=eng, expire_on_commit=False)
    yield SessionLocal
    eng.dispose()


def _seed_version(factory) -> canonical.JobVersion:
    with factory() as s:
        portal = ing.IngestionPortal(portal_id="lever", name="Lever")
        co = canonical.Company(name_canonical="acme", display_name="Acme")
        s.add_all([portal, co])
        s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id="x",
            canonical_url="https://x/x",
            listing_url="https://x/x",
        )
        s.add(listing)
        s.flush()
        job = canonical.Job(
            company_id=co.id,
            portal_uid=portal.id,
            external_id="x",
            canonical_url="https://x/x",
            source_listing_ref_uid=listing.id,
        )
        s.add(job)
        s.flush()
        v = canonical.JobVersion(
            job_id=job.id,
            content_hash="h",
            is_current=True,
            normalization_status=NormalizationStatus.COMPLETED,
            normalizer_version="0",
            title="t",
            description_markdown="d",
            source_url="https://x/x",
            extraction_metadata={},
            extraction_errors=[],
            fingerprint_hash="sha256:s",
            fingerprint_loose="sha256:l",
        )
        s.add(v)
        s.flush()
        s.add(
            cluster_models.DedupJob(
                job_version_id=v.id,
                status=DedupJobStatus.PENDING,
                enqueued_at=datetime.now(tz=timezone.utc),
            )
        )
        s.commit()
        return v


def test_callable_drives_service_and_commits(session_factory) -> None:
    version = _seed_version(session_factory)

    deduplicate_version_callable(
        job_version_id=str(version.id),
        session_factory=session_factory,
    )

    with session_factory() as s:
        outbox = s.execute(
            select(cluster_models.DedupJob).where(
                cluster_models.DedupJob.job_version_id == version.id
            )
        ).scalar_one()
        assert outbox.status == DedupJobStatus.DONE

        job = s.get(canonical.Job, version.job_id)
        assert job.cluster_id is not None


def test_callable_propagates_exception_and_outbox_is_failed(session_factory, monkeypatch) -> None:
    version = _seed_version(session_factory)

    def _boom(self, **kwargs):
        raise RuntimeError("injected")

    monkeypatch.setattr(
        "app.services.deduplication.matchers.TieredMatcher.find_or_create",
        _boom,
    )

    with pytest.raises(RuntimeError, match="injected"):
        deduplicate_version_callable(
            job_version_id=str(version.id),
            session_factory=session_factory,
        )

    with session_factory() as s:
        outbox = s.execute(
            select(cluster_models.DedupJob).where(
                cluster_models.DedupJob.job_version_id == version.id
            )
        ).scalar_one()
        assert outbox.status == DedupJobStatus.FAILED
        assert outbox.attempt_count == 1
        assert outbox.last_error is not None
        assert "injected" in outbox.last_error


def test_every_line_of_a_version_is_logged_under_its_portal(session_factory, log_records) -> None:
    version = _seed_version(session_factory)

    for _ in range(2):
        deduplicate_version_callable(
            job_version_id=str(version.id),
            session_factory=session_factory,
            enqueue_enhance_task=False,
        )

    lines = [r for r in log_records if r.component == "deduplication"]
    assert {"merge complete", "dedup skipped (already done)"} <= {r.message for r in lines}
    assert {r.domain for r in lines} == {"lever"}
