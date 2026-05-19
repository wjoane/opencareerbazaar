# apps/api/tests/test_dedup_engineered_fixtures.py
"""Engineered cross-portal duplicate scenarios — one per tier."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.services.deduplication.service import DeduplicationService
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason
from jobfitengine_normalization.enums import NormalizationStatus


@pytest.fixture()
def session() -> Iterator[Session]:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        yield s
    eng.dispose()


def _get_or_create_company(s: Session, name: str) -> canonical.Company:
    key = name.lower()
    existing = s.execute(
        select(canonical.Company).where(canonical.Company.name_canonical == key)
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    co = canonical.Company(name_canonical=key, display_name=name)
    s.add(co)
    s.flush()
    return co


def _seed(
    s: Session,
    *,
    portal_slug: str,
    external_id: str,
    canonical_url: str,
    title: str,
    company: str,
    fingerprint_strict: str,
    fingerprint_loose: str,
    country: str | None = None,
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
    v = canonical.JobVersion(
        job_id=job.id,
        content_hash=f"h-{external_id}",
        is_current=True,
        normalization_status=NormalizationStatus.COMPLETED,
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
    s.add(v)
    s.flush()
    if country:
        s.add(
            canonical.JobLocation(
                job_version_id=v.id,
                country_iso2=country,
                city="x",
                raw_text="x",
                is_primary=True,
            )
        )
        s.flush()
    s.add(
        cluster_models.DedupJob(
            job_version_id=v.id,
            status=DedupJobStatus.PENDING,
            enqueued_at=datetime.now(tz=timezone.utc),
        )
    )
    s.flush()
    return v


def test_tier1_url(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/shared",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:a",
        fingerprint_loose="sha256:loose-a",
    )
    svc.deduplicate_version(v1.id)
    session.flush()

    v2 = _seed(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/shared",
        title="Engineer (Remote)",
        company="Acme",
        fingerprint_strict="sha256:b",
        fingerprint_loose="sha256:loose-b",
    )
    svc.deduplicate_version(v2.id)
    session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == session.get(canonical.Job, v1.job_id).cluster_id
    assert j2.cluster_match_reason == MatchReason.URL


def test_tier2_strict_fingerprint(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Senior Engineer",
        company="Acme",
        fingerprint_strict="sha256:IDENTICAL",
        fingerprint_loose="sha256:loose-a",
    )
    svc.deduplicate_version(v1.id)
    session.flush()

    v2 = _seed(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="Senior Engineer",
        company="Acme",
        fingerprint_strict="sha256:IDENTICAL",
        fingerprint_loose="sha256:loose-b",
    )
    svc.deduplicate_version(v2.id)
    session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == session.get(canonical.Job, v1.job_id).cluster_id
    assert j2.cluster_match_reason == MatchReason.FINGERPRINT_STRICT


def test_tier3_loose_fingerprint(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:strict-a",
        fingerprint_loose="sha256:SHARED-LOOSE",
    )
    svc.deduplicate_version(v1.id)
    session.flush()

    v2 = _seed(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:strict-b",
        fingerprint_loose="sha256:SHARED-LOOSE",
    )
    svc.deduplicate_version(v2.id)
    session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == session.get(canonical.Job, v1.job_id).cluster_id
    assert j2.cluster_match_reason == MatchReason.FINGERPRINT_LOOSE


def test_tier4_fuzzy_title(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Senior Software Engineer",
        company="Acme",
        fingerprint_strict="sha256:strict-a",
        fingerprint_loose="sha256:loose-a",
        country="US",
    )
    svc.deduplicate_version(v1.id)
    session.flush()

    v2 = _seed(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="Software Engineer Senior",
        company="Acme",
        fingerprint_strict="sha256:strict-b",
        fingerprint_loose="sha256:loose-b",
        country="US",
    )
    svc.deduplicate_version(v2.id)
    session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == session.get(canonical.Job, v1.job_id).cluster_id
    assert j2.cluster_match_reason == MatchReason.FUZZY_TITLE


def test_no_match_creates_singletons(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:a",
        fingerprint_loose="sha256:loose-a",
        country="US",
    )
    svc.deduplicate_version(v1.id)
    session.flush()
    v2 = _seed(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="Designer",
        company="OtherCo",
        fingerprint_strict="sha256:b",
        fingerprint_loose="sha256:loose-b",
        country="DE",
    )
    svc.deduplicate_version(v2.id)
    session.flush()

    j1 = session.get(canonical.Job, v1.job_id)
    j2 = session.get(canonical.Job, v2.job_id)
    assert j1.cluster_id != j2.cluster_id
    assert j1.cluster_match_reason == MatchReason.SINGLETON
    assert j2.cluster_match_reason == MatchReason.SINGLETON
