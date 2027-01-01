# apps/api/tests/test_deduplication_service.py
"""DeduplicationService against in-memory SQLite."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.services.deduplication.service import DeduplicationService
from opencareerbazaar_deduplication import DedupJobStatus, MatchReason


@pytest.fixture()
def session() -> Iterator[Session]:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        yield s
    eng.dispose()


def _get_or_create_company(s: Session, name: str) -> canonical.Company:
    existing = s.execute(
        select(canonical.Company).where(canonical.Company.name_canonical == name.lower())
    ).scalar_one_or_none()
    if existing:
        return existing
    co = canonical.Company(name_canonical=name.lower(), display_name=name)
    s.add(co)
    s.flush()
    return co


def _seed_complete_version(
    s: Session,
    *,
    portal_slug: str,
    external_id: str,
    canonical_url: str,
    title: str,
    company: str,
    fingerprint_strict: str = "sha256:strict",
    fingerprint_loose: str = "sha256:loose",
    normalized_at: datetime | None = None,
) -> canonical.JobVersion:
    portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
    s.add(portal)
    s.flush()
    co = _get_or_create_company(s, company)
    listing = ing.SourceListingRef(
        portal_uid=portal.id,
        external_id=external_id,
        canonical_url=canonical_url,
        listing_url=canonical_url,
    )
    s.add(listing)
    s.flush()
    job = canonical.Job(
        company_id=co.id,
        portal_uid=portal.id,
        external_id=external_id,
        canonical_url=canonical_url,
        source_listing_ref_uid=listing.id,
    )
    s.add(job)
    s.flush()
    version = canonical.JobVersion(
        job_id=job.id,
        content_hash=f"h-{external_id}",
        is_current=True,
        normalization_status="completed",
        normalizer_version="0",
        normalized_at=normalized_at or datetime.now(tz=timezone.utc),
        title=title,
        description_markdown="d",
        source_url=canonical_url,
        extraction_metadata={},
        extraction_errors=[],
        fingerprint_hash=fingerprint_strict,
        fingerprint_loose=fingerprint_loose,
    )
    s.add(version)
    s.flush()
    s.add(
        cluster_models.DedupJob(
            job_version_id=version.id,
            status=DedupJobStatus.PENDING,
            enqueued_at=datetime.now(tz=timezone.utc),
        )
    )
    s.flush()
    return version


def test_singleton_create_assigns_cluster_and_marks_outbox_done(session) -> None:
    version = _seed_complete_version(
        session,
        portal_slug="lever",
        external_id="x",
        canonical_url="https://x/x",
        title="Engineer",
        company="Acme",
    )

    DeduplicationService(session).deduplicate_version(version.id)
    session.flush()

    job = session.get(canonical.Job, version.job_id)
    assert job.cluster_id is not None
    assert job.cluster_match_reason == MatchReason.SINGLETON

    cluster_row = session.get(cluster_models.JobCluster, job.cluster_id)
    assert cluster_row.match_reason == MatchReason.SINGLETON
    assert cluster_row.member_count == 1
    assert cluster_row.title == "Engineer"
    assert cluster_row.merge_strategy == "recency-fill-v1"

    outbox = session.execute(
        select(cluster_models.DedupJob).where(cluster_models.DedupJob.job_version_id == version.id)
    ).scalar_one()
    assert outbox.status == DedupJobStatus.DONE
    assert outbox.processed_at is not None
    assert outbox.attempt_count == 1


def test_skips_failed_normalization_version(session) -> None:
    version = _seed_complete_version(
        session,
        portal_slug="lever",
        external_id="x",
        canonical_url="https://x/x",
        title="t",
        company="Acme",
    )
    version.normalization_status = "failed"
    session.flush()

    DeduplicationService(session).deduplicate_version(version.id)
    session.flush()

    job = session.get(canonical.Job, version.job_id)
    assert job.cluster_id is None

    outbox = session.execute(
        select(cluster_models.DedupJob).where(cluster_models.DedupJob.job_version_id == version.id)
    ).scalar_one()
    assert outbox.status == DedupJobStatus.DONE


def test_idempotent_when_outbox_already_done(session) -> None:
    version = _seed_complete_version(
        session,
        portal_slug="lever",
        external_id="x",
        canonical_url="https://x/x",
        title="t",
        company="Acme",
    )

    svc = DeduplicationService(session)
    svc.deduplicate_version(version.id)
    session.flush()

    job_before = session.get(canonical.Job, version.job_id)
    cluster_id_before = job_before.cluster_id

    # Second call: outbox is already done. No-op.
    svc.deduplicate_version(version.id)
    session.flush()

    job_after = session.get(canonical.Job, version.job_id)
    assert job_after.cluster_id == cluster_id_before


def test_failed_path_re_raises_and_leaves_session_clean(session, monkeypatch) -> None:
    version = _seed_complete_version(
        session,
        portal_slug="lever",
        external_id="x",
        canonical_url="https://x/x",
        title="t",
        company="Acme",
    )
    session.commit()  # survive the subsequent rollback

    from app.services.deduplication import matchers

    def _boom(*_a, **_kw):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(matchers.TieredMatcher, "find_or_create", _boom)

    with pytest.raises(RuntimeError, match="simulated failure"):
        DeduplicationService(session).deduplicate_version(version.id)
    session.rollback()

    # Service is flush-only — it never commits FAILED state.
    # The worker's _mark_outbox_failed (fresh session) handles that.
    outbox = session.execute(
        select(cluster_models.DedupJob).where(cluster_models.DedupJob.job_version_id == version.id)
    ).scalar_one()
    assert outbox.status == DedupJobStatus.PENDING
    assert outbox.last_error is None


def test_second_member_joins_existing_cluster_and_refreshes_snapshot(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed_complete_version(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/shared",
        title="Senior Engineer",
        company="Acme",
        fingerprint_strict="sha256:strict-1",
        fingerprint_loose="sha256:loose",
        normalized_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
    )
    svc.deduplicate_version(v1.id)
    session.flush()
    cluster_id = session.get(canonical.Job, v1.job_id).cluster_id

    v2 = _seed_complete_version(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/shared",  # tier 1 URL match
        title="Senior Software Engineer",
        company="Acme",
        fingerprint_strict="sha256:strict-2",
        fingerprint_loose="sha256:loose",
        normalized_at=datetime(2026, 5, 10, tzinfo=timezone.utc),
    )
    svc.deduplicate_version(v2.id)
    session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == cluster_id
    assert j2.cluster_match_reason == MatchReason.URL
    c = session.get(cluster_models.JobCluster, cluster_id)
    assert c.member_count == 2
    assert c.title == "Senior Software Engineer"
    assert c.match_reason == MatchReason.SINGLETON  # cluster's own origin reason unchanged


def test_three_members_all_join_same_cluster(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed_complete_version(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="t",
        company="Acme",
        fingerprint_loose="sha256:LOOSE",
    )
    svc.deduplicate_version(v1.id)
    session.flush()
    cid = session.get(canonical.Job, v1.job_id).cluster_id

    v2 = _seed_complete_version(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="t",
        company="Acme",
        fingerprint_loose="sha256:LOOSE",
    )
    svc.deduplicate_version(v2.id)

    v3 = _seed_complete_version(
        session,
        portal_slug="wwr",
        external_id="3",
        canonical_url="https://x/c",
        title="t",
        company="Acme",
        fingerprint_loose="sha256:LOOSE",
    )
    svc.deduplicate_version(v3.id)
    session.flush()

    for v in (v1, v2, v3):
        assert session.get(canonical.Job, v.job_id).cluster_id == cid
    assert session.get(cluster_models.JobCluster, cid).member_count == 3


def test_merge_creates_and_resets_cluster_enhancer_outbox(session) -> None:
    """M21: every snapshot (re)merge queues the cluster for enhancement."""
    from app.models import enhancement as enh_models

    version = _seed_complete_version(
        session,
        portal_slug="lever",
        external_id="x",
        canonical_url="https://x/x",
        title="Engineer",
        company="Acme",
    )

    cluster_id = DeduplicationService(session).deduplicate_version(version.id)
    session.flush()

    assert cluster_id is not None
    outbox = session.execute(
        select(enh_models.EnhancerJob).where(
            enh_models.EnhancerJob.cluster_id == cluster_id
        )
    ).scalar_one()
    assert outbox.status == enh_models.EnhancerJobStatus.QUEUED

    # A later re-merge resets a terminal outbox row in place.
    outbox.status = enh_models.EnhancerJobStatus.COMPLETED
    outbox.last_error = "stale"
    session.flush()
    second = _seed_complete_version(
        session,
        portal_slug="ashby",
        external_id="y",
        canonical_url="https://y/y",
        title="Engineer",
        company="Acme",
    )
    DeduplicationService(session).deduplicate_version(second.id)
    session.flush()

    rows = session.execute(select(enh_models.EnhancerJob)).scalars().all()
    queued = [r for r in rows if r.cluster_id == cluster_id]
    assert len(queued) == 1
    assert queued[0].status == enh_models.EnhancerJobStatus.QUEUED
    assert queued[0].last_error is None
