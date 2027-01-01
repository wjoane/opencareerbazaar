"""TieredMatcher orchestrator: short-circuit + tie-break + singleton."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.services.deduplication.matchers import (
    TieredMatcher,
)
from opencareerbazaar_deduplication import MatchReason


@pytest.fixture()
def session() -> Iterator[Session]:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        yield s
    eng.dispose()


def _get_or_create_company(s: Session, *, company: str) -> canonical.Company:
    name_canonical = company.lower()
    row = s.execute(
        select(canonical.Company).where(canonical.Company.name_canonical == name_canonical)
    ).scalar_one_or_none()
    if row is None:
        row = canonical.Company(name_canonical=name_canonical, display_name=company)
        s.add(row)
        s.flush()
    return row


def _seed_clustered_job(
    s: Session,
    *,
    cluster_obj: cluster_models.JobCluster,
    portal_slug: str,
    external_id: str,
    canonical_url: str,
    title: str,
    company: str,
    fingerprint_strict: str,
    fingerprint_loose: str,
    country: str | None = None,
) -> canonical.Job:
    portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
    s.add(portal)
    s.flush()
    company_row = _get_or_create_company(s, company=company)
    listing = ing.SourceListingRef(
        portal_uid=portal.id,
        external_id=external_id,
        canonical_url=canonical_url,
        listing_url=canonical_url,
    )
    s.add(listing)
    s.flush()
    job = canonical.Job(
        company_id=company_row.id,
        portal_uid=portal.id,
        external_id=external_id,
        canonical_url=canonical_url,
        source_listing_ref_uid=listing.id,
        cluster_id=cluster_obj.id,
        cluster_match_reason=cluster_obj.match_reason,
    )
    s.add(job)
    s.flush()
    version = canonical.JobVersion(
        job_id=job.id,
        content_hash=f"h-{external_id}",
        is_current=True,
        normalization_status="completed",
        normalizer_version="0",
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
    if country:
        s.add(
            canonical.JobLocation(
                job_version_id=version.id,
                country_iso2=country,
                city="x",
                raw_text="x",
                is_primary=True,
            )
        )
        s.flush()
    return job


def _seed_unclustered_version(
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
) -> canonical.JobVersion:
    portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
    s.add(portal)
    s.flush()
    company_row = _get_or_create_company(s, company=company)
    listing = ing.SourceListingRef(
        portal_uid=portal.id,
        external_id=external_id,
        canonical_url=canonical_url,
        listing_url=canonical_url,
    )
    s.add(listing)
    s.flush()
    job = canonical.Job(
        company_id=company_row.id,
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
    if country:
        s.add(
            canonical.JobLocation(
                job_version_id=version.id,
                country_iso2=country,
                city="x",
                raw_text="x",
                is_primary=True,
            )
        )
        s.flush()
    return version


def _empty_cluster(
    s: Session, *, reason: MatchReason, fp_loose: str = "sha256:loose"
) -> cluster_models.JobCluster:
    c = cluster_models.JobCluster(
        match_reason=reason,
        merge_strategy="recency-fill-v1",
        fingerprint_loose=fp_loose,
        member_count=1,
        merged_at=datetime.now(tz=timezone.utc),
        created_at=datetime.now(tz=timezone.utc),
        updated_at=datetime.now(tz=timezone.utc),
        title="t",
        description_markdown="d",
    )
    s.add(c)
    s.flush()
    return c


def test_tiered_matcher_creates_singleton_when_no_candidates(session) -> None:
    new_version = _seed_unclustered_version(
        session,
        portal_slug="lever",
        external_id="x",
        canonical_url="https://x/x",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:s",
        fingerprint_loose="sha256:l",
    )
    matcher = TieredMatcher.default()
    cluster_obj, reason = matcher.find_or_create(version=new_version, session=session)

    assert reason is MatchReason.SINGLETON
    assert cluster_obj.match_reason is MatchReason.SINGLETON
    assert cluster_obj.member_count == 1


def test_tiered_matcher_short_circuits_on_first_match(session) -> None:
    # Existing cluster with one member matched by URL tier.
    cluster_obj = _empty_cluster(session, reason=MatchReason.URL)
    _seed_clustered_job(
        session,
        cluster_obj=cluster_obj,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:s-a",
        fingerprint_loose="sha256:l-a",
        country="US",
    )
    # New arrival that matches BOTH URL (tier 1) and loose fingerprint
    # (would be tier 3 if URL didn't fire).
    new_version = _seed_unclustered_version(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/a",  # same URL
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:s-b",
        fingerprint_loose="sha256:l-a",
        country="US",
    )

    matcher = TieredMatcher.default()
    matched_cluster, reason = matcher.find_or_create(
        version=new_version,
        session=session,
    )
    assert matched_cluster.id == cluster_obj.id
    assert reason is MatchReason.URL


def test_tiered_matcher_tie_breaks_on_largest_then_lowest_uuid(session) -> None:
    # Two existing clusters share a loose fingerprint via different
    # cluster member sets. We hand-craft this so tier-3 returns
    # candidates from BOTH clusters; the orchestrator must pick the
    # cluster with more matched members.
    fp_loose = "sha256:LOOSE-shared"
    big = _empty_cluster(session, reason=MatchReason.FINGERPRINT_LOOSE, fp_loose=fp_loose)
    small = _empty_cluster(session, reason=MatchReason.FINGERPRINT_LOOSE, fp_loose=fp_loose)

    # Two members in `big`, one in `small`. Each member shares the loose fingerprint.
    _seed_clustered_job(
        session,
        cluster_obj=big,
        portal_slug="lever",
        external_id="b1",
        canonical_url="https://x/b1",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:b1",
        fingerprint_loose=fp_loose,
    )
    _seed_clustered_job(
        session,
        cluster_obj=big,
        portal_slug="remotive",
        external_id="b2",
        canonical_url="https://x/b2",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:b2",
        fingerprint_loose=fp_loose,
    )
    _seed_clustered_job(
        session,
        cluster_obj=small,
        portal_slug="wwr",
        external_id="s1",
        canonical_url="https://x/s1",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:s1",
        fingerprint_loose=fp_loose,
    )

    new_version = _seed_unclustered_version(
        session,
        portal_slug="ashby",
        external_id="new",
        canonical_url="https://x/new",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:new",
        fingerprint_loose=fp_loose,
    )

    matched_cluster, reason = TieredMatcher.default().find_or_create(
        version=new_version,
        session=session,
    )
    assert matched_cluster.id == big.id
    assert reason is MatchReason.FINGERPRINT_LOOSE


def test_tiered_matcher_ignores_unclustered_candidates(session) -> None:
    # Even if a strict-fingerprint sibling exists but has no cluster_id
    # yet (e.g., its own outbox row hasn't been processed), we treat
    # this arrival as a singleton — we don't create a cluster from
    # unclustered peers.
    _seed_unclustered_version(
        session,
        portal_slug="lever",
        external_id="a",
        canonical_url="https://x/a",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:STRICT",
        fingerprint_loose="sha256:l",
    )
    new_version = _seed_unclustered_version(
        session,
        portal_slug="remotive",
        external_id="b",
        canonical_url="https://x/b",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:STRICT",
        fingerprint_loose="sha256:l",
    )
    cluster_obj, reason = TieredMatcher.default().find_or_create(
        version=new_version,
        session=session,
    )
    assert reason is MatchReason.SINGLETON
    assert cluster_obj.member_count == 1
