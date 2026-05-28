"""Unit tests for ``app.scripts.dedup_demo``.

Drives the script over an in-memory SQLite database with seeded
``dedup_jobs`` outbox rows. :class:`DeduplicationService` is stubbed so
its tiered matcher does not have to run — the wrapper concerns this
test cares about are pending-job discovery, ``--reset`` behavior, and
exit semantics.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.scripts import dedup_demo
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason
from jobfitengine_normalization.enums import NormalizationStatus


@pytest.fixture()
def session_factory():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Local = sessionmaker(bind=eng, expire_on_commit=False)
    yield Local
    eng.dispose()


def _seed_pending(
    factory,
    *,
    portal_slug: str,
    external_id: str = "x",
    status: DedupJobStatus = DedupJobStatus.PENDING,
) -> tuple[uuid.UUID, uuid.UUID]:
    """Seed one pending dedup_jobs row and return (job_id, version_id)."""

    with factory() as s:
        portal = s.execute(
            select(ing.IngestionPortal).where(
                ing.IngestionPortal.portal_id == portal_slug
            )
        ).scalar_one_or_none()
        if portal is None:
            portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
            s.add(portal)
            s.flush()
        co = canonical.Company(
            name_canonical=f"co-{external_id}",
            display_name=f"Co {external_id}",
        )
        s.add(co)
        s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id=external_id,
            canonical_url=f"https://x/{external_id}",
            listing_url=f"https://x/{external_id}",
        )
        s.add(listing)
        s.flush()
        job = canonical.Job(
            company_id=co.id,
            portal_uid=portal.id,
            external_id=external_id,
            canonical_url=f"https://x/{external_id}",
            source_listing_ref_uid=listing.id,
        )
        s.add(job)
        s.flush()
        v = canonical.JobVersion(
            job_id=job.id,
            content_hash=f"h-{external_id}",
            is_current=True,
            normalization_status=NormalizationStatus.COMPLETED,
            normalizer_version="0",
            title="t",
            description_markdown="d",
            source_url=f"https://x/{external_id}",
            extraction_metadata={},
            extraction_errors=[],
            fingerprint_hash=f"sha256:s-{external_id}",
            fingerprint_loose=f"sha256:l-{external_id}",
        )
        s.add(v)
        s.flush()
        s.add(
            cluster_models.DedupJob(
                job_version_id=v.id,
                status=status,
                enqueued_at=datetime.now(tz=timezone.utc),
            )
        )
        s.commit()
        return job.id, v.id


def _stub_service_assigning_cluster(monkeypatch):
    """Replace DeduplicationService with one that creates a single cluster.

    The real service runs a tiered matcher + merge strategy; for these
    wrapper tests we only need it to (a) flip ``DedupJob.status`` to
    ``DONE`` and (b) assign every selected job to a cluster.
    """

    class _StubService:
        def __init__(self, session):
            self._s = session

        def deduplicate_version(self, version_id):
            outbox = self._s.execute(
                select(cluster_models.DedupJob).where(
                    cluster_models.DedupJob.job_version_id == version_id
                )
            ).scalar_one()
            outbox.status = DedupJobStatus.DONE
            outbox.processed_at = datetime.now(tz=timezone.utc)
            version = self._s.get(canonical.JobVersion, version_id)
            job = self._s.get(canonical.Job, version.job_id)
            cluster = cluster_models.JobCluster(
                match_reason=MatchReason.FINGERPRINT_STRICT,
                merge_strategy="stub",
                fingerprint_loose=version.fingerprint_loose,
                member_count=1,
                title=version.title,
                description_markdown=version.description_markdown,
            )
            self._s.add(cluster)
            self._s.flush()
            job.cluster_id = cluster.id
            job.cluster_match_reason = MatchReason.FINGERPRINT_STRICT
            self._s.flush()

    monkeypatch.setattr(dedup_demo, "DeduplicationService", _StubService)


def test_empty_queue_returns_2(session_factory, monkeypatch, tmp_path):
    monkeypatch.setattr(dedup_demo, "get_session_factory", lambda: session_factory)
    code = dedup_demo.main(["--out", str(tmp_path)])
    assert code == 2


def test_happy_path_returns_0_and_writes_summary(
    session_factory, monkeypatch, tmp_path
):
    _seed_pending(session_factory, portal_slug="a", external_id="x1")
    _seed_pending(session_factory, portal_slug="a", external_id="x2")
    monkeypatch.setattr(dedup_demo, "get_session_factory", lambda: session_factory)
    _stub_service_assigning_cluster(monkeypatch)

    code = dedup_demo.main(["--out", str(tmp_path)])

    assert code == 0
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["processed"] == 2
    assert summary["failed"] == 0
    assert summary["total_clusters"] == 2

    with session_factory() as s:
        outstanding = s.execute(
            select(cluster_models.DedupJob).where(
                cluster_models.DedupJob.status == DedupJobStatus.PENDING
            )
        ).scalars().all()
        assert outstanding == []


def test_portal_filter_restricts_pending_selection(
    session_factory, monkeypatch, tmp_path
):
    wanted_job, _ = _seed_pending(
        session_factory, portal_slug="wanted", external_id="w"
    )
    skipped_job, _ = _seed_pending(
        session_factory, portal_slug="skipped", external_id="s"
    )
    monkeypatch.setattr(dedup_demo, "get_session_factory", lambda: session_factory)
    _stub_service_assigning_cluster(monkeypatch)

    code = dedup_demo.main(["--portal", "wanted", "--out", str(tmp_path)])

    assert code == 0
    with session_factory() as s:
        assert s.get(canonical.Job, wanted_job).cluster_id is not None
        assert s.get(canonical.Job, skipped_job).cluster_id is None


def test_reset_wipes_clusters_and_repends_dedup_jobs(
    session_factory, monkeypatch, tmp_path
):
    """``--reset`` must restore the queue so jobs can be re-clustered."""

    _seed_pending(session_factory, portal_slug="a", external_id="x1")
    monkeypatch.setattr(dedup_demo, "get_session_factory", lambda: session_factory)
    _stub_service_assigning_cluster(monkeypatch)

    # First run: queue drains, cluster appears.
    first = dedup_demo.main(["--out", str(tmp_path)])
    assert first == 0
    with session_factory() as s:
        assert s.execute(select(cluster_models.JobCluster)).scalars().all()
        assert (
            s.execute(
                select(cluster_models.DedupJob).where(
                    cluster_models.DedupJob.status == DedupJobStatus.PENDING
                )
            )
            .scalars()
            .all()
            == []
        )

    # Second run with --reset: clusters wiped, queue repopulated.
    second = dedup_demo.main(["--reset", "--out", str(tmp_path)])
    assert second == 0
    with session_factory() as s:
        # Clusters are wiped + recreated by the second pass; what matters
        # is the reset half: every Job.cluster_id was nulled then reassigned.
        jobs = s.execute(select(canonical.Job)).scalars().all()
        assert all(j.cluster_id is not None for j in jobs)
        # And the dedup_jobs that existed pre-reset are now DONE again.
        assert (
            s.execute(
                select(cluster_models.DedupJob).where(
                    cluster_models.DedupJob.status == DedupJobStatus.PENDING
                )
            )
            .scalars()
            .all()
            == []
        )


def test_reset_with_no_pending_after_reset_drains(
    session_factory, monkeypatch, tmp_path
):
    """Even when DedupJob rows already finished, --reset re-pends them."""

    job_id, _ = _seed_pending(
        session_factory,
        portal_slug="a",
        external_id="x",
        status=DedupJobStatus.DONE,
    )
    monkeypatch.setattr(dedup_demo, "get_session_factory", lambda: session_factory)
    _stub_service_assigning_cluster(monkeypatch)

    # Without --reset, the DONE row is invisible → exit 2.
    assert dedup_demo.main(["--out", str(tmp_path)]) == 2
    # With --reset, the queue is reopened → exit 0.
    assert dedup_demo.main(["--reset", "--out", str(tmp_path)]) == 0
    with session_factory() as s:
        assert s.get(canonical.Job, job_id).cluster_id is not None


def test_dedup_failure_returns_1(session_factory, monkeypatch, tmp_path):
    _seed_pending(session_factory, portal_slug="a", external_id="x")
    monkeypatch.setattr(dedup_demo, "get_session_factory", lambda: session_factory)

    class _BoomService:
        def __init__(self, session):
            self._s = session

        def deduplicate_version(self, _version_id):
            raise RuntimeError("matcher exploded")

    monkeypatch.setattr(dedup_demo, "DeduplicationService", _BoomService)

    code = dedup_demo.main(["--out", str(tmp_path)])
    assert code == 1
    summary = json.loads((tmp_path / "_summary.json").read_text())
    assert summary["failed"] == 1
