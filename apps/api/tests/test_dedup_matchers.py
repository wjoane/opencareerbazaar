# apps/api/tests/test_dedup_matchers.py
"""MatcherTier protocol + tier implementations against in-memory SQLite."""

from __future__ import annotations

from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from sqlalchemy import select

from app.db.base import Base
from app.models import canonical, ingestion as ing
from app.services.deduplication.matchers import MatcherTier


@pytest.fixture()
def session() -> Iterator[Session]:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        yield s
    eng.dispose()


def _seed_job(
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
    city: str | None = None,
) -> canonical.Job:
    portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
    s.add(portal)
    s.flush()
    name_canonical = company.lower()
    company_row = s.execute(
        select(canonical.Company).where(canonical.Company.name_canonical == name_canonical)
    ).scalar_one_or_none()
    if company_row is None:
        company_row = canonical.Company(
            name_canonical=name_canonical,
            display_name=company,
        )
        s.add(company_row)
        s.flush()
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
    if country or city:
        s.add(
            canonical.JobLocation(
                job_version_id=version.id,
                country_iso2=country,
                city=city,
                raw_text=f"{city or ''}, {country or ''}".strip(", "),
                is_primary=True,
            )
        )
        s.flush()
    return job


def test_matcher_tier_is_a_protocol() -> None:
    # The protocol defines the method signature; concrete tiers in Tasks
    # 11–14 implement it.
    assert hasattr(MatcherTier, "name")
    assert callable(getattr(MatcherTier, "find_candidates", None))


def test_url_tier_finds_jobs_sharing_canonical_url(session) -> None:
    from app.services.deduplication.matchers import UrlMatcherTier

    a = _seed_job(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://example.com/jobs/123",
        title="Senior Engineer",
        company="Acme",
        fingerprint_strict="sha256:strict-a",
        fingerprint_loose="sha256:loose-a",
    )
    b = _seed_job(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://example.com/jobs/123",  # same URL
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:strict-b",
        fingerprint_loose="sha256:loose-b",
    )
    # Distractor with a different URL.
    _seed_job(
        session,
        portal_slug="wwr",
        external_id="3",
        canonical_url="https://example.com/jobs/999",
        title="Other Role",
        company="Acme",
        fingerprint_strict="sha256:strict-c",
        fingerprint_loose="sha256:loose-c",
    )
    session.flush()

    tier = UrlMatcherTier()
    assert tier.name.value == "url"

    new_version = session.get(canonical.Job, b.id).versions[0]
    candidates = tier.find_candidates(version=new_version, session=session)

    # The matcher returns Jobs *other than* the one we're matching.
    candidate_ids = {c.id for c in candidates}
    assert a.id in candidate_ids
    assert b.id not in candidate_ids
    assert len(candidates) == 1


def test_url_tier_returns_empty_when_no_match(session) -> None:
    from app.services.deduplication.matchers import UrlMatcherTier

    a = _seed_job(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://example.com/jobs/123",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:s",
        fingerprint_loose="sha256:l",
    )
    session.flush()
    version = session.get(canonical.Job, a.id).versions[0]
    assert UrlMatcherTier().find_candidates(version=version, session=session) == []


def test_strict_fp_tier_finds_jobs_sharing_strict_fingerprint(session) -> None:
    from app.services.deduplication.matchers import StrictFingerprintTier

    a = _seed_job(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:STRICT",
        fingerprint_loose="sha256:loose-a",
    )
    b = _seed_job(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:STRICT",
        fingerprint_loose="sha256:loose-b",
    )
    _seed_job(
        session,
        portal_slug="wwr",
        external_id="3",
        canonical_url="https://x/c",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:OTHER",
        fingerprint_loose="sha256:loose-c",
    )
    session.flush()

    tier = StrictFingerprintTier()
    new_version = session.get(canonical.Job, b.id).versions[0]
    candidates = tier.find_candidates(version=new_version, session=session)

    assert {c.id for c in candidates} == {a.id}


def test_strict_fp_tier_ignores_non_current_versions(session) -> None:
    from app.services.deduplication.matchers import StrictFingerprintTier

    a = _seed_job(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:STRICT",
        fingerprint_loose="sha256:loose",
    )
    # Demote a's current version, simulate a re-normalize with a
    # different strict fingerprint.
    cur = a.versions[0]
    cur.is_current = False
    session.add(
        canonical.JobVersion(
            job_id=a.id,
            content_hash="h2",
            is_current=True,
            normalization_status="completed",
            normalizer_version="0",
            title="t",
            description_markdown="d",
            source_url=a.canonical_url,
            extraction_metadata={},
            extraction_errors=[],
            fingerprint_hash="sha256:DIFFERENT",
            fingerprint_loose="sha256:loose",
        )
    )
    session.flush()

    b = _seed_job(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:STRICT",
        fingerprint_loose="sha256:loose-b",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    # a's CURRENT fingerprint is "sha256:DIFFERENT", so it should not match.
    assert (
        StrictFingerprintTier().find_candidates(
            version=new_version,
            session=session,
        )
        == []
    )


def test_loose_fp_tier_collapses_salary_disagreement(session) -> None:
    from app.services.deduplication.matchers import LooseFingerprintTier

    a = _seed_job(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:STRICT-A",
        fingerprint_loose="sha256:LOOSE",
    )
    b = _seed_job(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="Engineer",
        company="Acme",
        fingerprint_strict="sha256:STRICT-B",
        fingerprint_loose="sha256:LOOSE",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    assert {
        c.id for c in LooseFingerprintTier().find_candidates(version=new_version, session=session)
    } == {a.id}


def test_loose_fp_tier_ignores_non_current(session) -> None:
    from app.services.deduplication.matchers import LooseFingerprintTier

    a = _seed_job(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:s",
        fingerprint_loose="sha256:LOOSE",
    )
    cur = a.versions[0]
    cur.is_current = False
    session.add(
        canonical.JobVersion(
            job_id=a.id,
            content_hash="h2",
            is_current=True,
            normalization_status="completed",
            normalizer_version="0",
            title="t",
            description_markdown="d",
            source_url="https://x/a",
            extraction_metadata={},
            extraction_errors=[],
            fingerprint_hash="sha256:s2",
            fingerprint_loose="sha256:OTHER",
        )
    )
    session.flush()

    b = _seed_job(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="t",
        company="Acme",
        fingerprint_strict="sha256:b",
        fingerprint_loose="sha256:LOOSE",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    assert (
        LooseFingerprintTier().find_candidates(
            version=new_version,
            session=session,
        )
        == []
    )


def test_fuzzy_title_tier_matches_within_block(session) -> None:
    from app.services.deduplication.matchers import FuzzyTitleTier

    a = _seed_job(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Senior Software Engineer",
        company="Acme",
        fingerprint_strict="sha256:s-a",
        fingerprint_loose="sha256:l-a",
        country="US",
        city="Denver",
    )
    b = _seed_job(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="Senior Software Enginer",
        company="Acme",
        fingerprint_strict="sha256:s-b",
        fingerprint_loose="sha256:l-b",
        country="US",
        city="Other",
    )
    # Distractor: same company, different country.
    _seed_job(
        session,
        portal_slug="wwr",
        external_id="3",
        canonical_url="https://x/c",
        title="Senior Software Engineer",
        company="Acme",
        fingerprint_strict="sha256:s-c",
        fingerprint_loose="sha256:l-c",
        country="DE",
        city="Berlin",
    )
    # Distractor: different company, same country, same title.
    _seed_job(
        session,
        portal_slug="ashby",
        external_id="4",
        canonical_url="https://x/d",
        title="Senior Software Engineer",
        company="Other Co",
        fingerprint_strict="sha256:s-d",
        fingerprint_loose="sha256:l-d",
        country="US",
        city="Denver",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    candidates = FuzzyTitleTier().find_candidates(version=new_version, session=session)
    assert {c.id for c in candidates} == {a.id}


def test_fuzzy_title_tier_filters_low_ratio(session) -> None:
    from app.services.deduplication.matchers import FuzzyTitleTier

    _seed_job(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Senior Software Engineer",
        company="Acme",
        fingerprint_strict="sha256:s-a",
        fingerprint_loose="sha256:l-a",
        country="US",
        city="x",
    )
    b = _seed_job(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="Senior Software Architect",
        company="Acme",
        fingerprint_strict="sha256:s-b",
        fingerprint_loose="sha256:l-b",
        country="US",
        city="x",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    assert (
        FuzzyTitleTier().find_candidates(
            version=new_version,
            session=session,
        )
        == []
    )


def test_fuzzy_title_tier_requires_primary_country(session) -> None:
    from app.services.deduplication.matchers import FuzzyTitleTier

    _seed_job(
        session,
        portal_slug="lever",
        external_id="1",
        canonical_url="https://x/a",
        title="Senior Engineer",
        company="Acme",
        fingerprint_strict="sha256:s-a",
        fingerprint_loose="sha256:l-a",
        country="US",
        city="x",
    )
    # b has NO primary location → ineligible for tier 4.
    b = _seed_job(
        session,
        portal_slug="remotive",
        external_id="2",
        canonical_url="https://x/b",
        title="Senior Engineer",
        company="Acme",
        fingerprint_strict="sha256:s-b",
        fingerprint_loose="sha256:l-b",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    assert (
        FuzzyTitleTier().find_candidates(
            version=new_version,
            session=session,
        )
        == []
    )
