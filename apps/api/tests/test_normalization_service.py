from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.base import Base
from app.models import canonical, ingestion as ing
from app.services.normalization.service import NormalizationService
from opencareerbazaar_normalization import (
    NormalizationStatus,
    NormalizedCompany,
    NormalizedJobVersion,
    NormalizedLocation,
)


@pytest.fixture()
def session():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    with Local() as s:
        portal = ing.IngestionPortal(portal_id="lever-palantir", name="Lever Palantir")
        s.add(portal)
        s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id="abc",
            canonical_url="https://jobs.lever.co/palantir/abc",
            listing_url="https://jobs.lever.co/palantir/abc",
        )
        s.add(listing)
        s.flush()
        snapshot = ing.RawListingSnapshot(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            driver="json_api",
            storage_key="x/y/z.json",
            content_hash="sha256:abc",
            fetched_at=datetime.now(tz=timezone.utc),
        )
        s.add(snapshot)
        s.flush()
        norm_job = ing.NormalizerJob(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snapshot.id,
        )
        s.add(norm_job)
        s.commit()
        yield s, portal, listing, snapshot, norm_job


def _make_nv(content_hash: str = "sha256:abc") -> NormalizedJobVersion:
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
        locations=[
            NormalizedLocation(
                raw_text="Seattle, WA",
                country_iso2="US",
                region="WA",
                city="Seattle",
                is_primary=True,
            )
        ],
    )


def test_first_persist_creates_company_job_and_version(session) -> None:
    s, portal, listing, snapshot, norm_job = session
    svc = NormalizationService(s)
    svc.persist(nv=_make_nv(), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id)

    companies = s.scalars(select(canonical.Company)).all()
    jobs = s.scalars(select(canonical.Job)).all()
    versions = s.scalars(select(canonical.JobVersion)).all()
    assert len(companies) == 1 and companies[0].display_name == "Palantir"
    assert len(jobs) == 1 and jobs[0].external_id == "abc"
    assert len(versions) == 1
    assert versions[0].is_current is True
    assert versions[0].locations[0].country_iso2 == "US"


def test_persist_preserves_display_name_on_domain_match(session) -> None:
    s, portal, listing, snapshot, norm_job = session
    s.add(
        canonical.Company(
            name_canonical="palantir technologies",
            display_name="Palantir Technologies",
            match_key="palantir technologies",
            domain="palantir.com",
        )
    )
    s.flush()
    nv = _make_nv().model_copy(
        update={
            "company": NormalizedCompany(
                name="Palantir", website_url="https://www.palantir.com/careers"
            )
        }
    )

    NormalizationService(s).persist(
        nv=nv, normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id
    )

    company = s.scalars(select(canonical.Company)).one()
    # Domain-tier match with a genuinely different name -> name is NOT overwritten.
    assert company.display_name == "Palantir Technologies"


def test_persist_refreshes_display_name_on_same_identity(session) -> None:
    s, portal, listing, snapshot, norm_job = session
    s.add(
        canonical.Company(
            name_canonical="palantir",
            display_name="palantir",
            match_key="palantir",
        )
    )
    s.flush()

    NormalizationService(s).persist(
        nv=_make_nv(), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id
    )

    company = s.scalars(select(canonical.Company)).one()
    # Same normalized identity -> keep the freshest display form.
    assert company.display_name == "Palantir"


def test_same_content_hash_is_noop(session) -> None:
    s, portal, listing, snapshot, norm_job = session
    svc = NormalizationService(s)
    svc.persist(nv=_make_nv(), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id)
    svc.persist(nv=_make_nv(), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id)

    versions = s.scalars(select(canonical.JobVersion)).all()
    assert len(versions) == 1


def test_new_content_hash_flips_is_current(session) -> None:
    s, portal, listing, snapshot, norm_job = session
    svc = NormalizationService(s)
    svc.persist(
        nv=_make_nv("sha256:v1"), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id
    )
    svc.persist(
        nv=_make_nv("sha256:v2"), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id
    )

    versions = s.scalars(select(canonical.JobVersion)).all()
    assert len(versions) == 2
    current = [v for v in versions if v.is_current]
    assert len(current) == 1 and current[0].content_hash == "sha256:v2"


def test_persist_creates_dedup_job_not_enhancer_job(session) -> None:
    from app.models import cluster as cluster_models, enhancement as enh_models

    s, portal, listing, snapshot, norm_job = session
    NormalizationService(s).persist(
        nv=_make_nv(), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id
    )

    # M21: normalization hands off straight to dedup; enhancement runs on
    # clusters after dedup, so no EnhancerJob exists at this point.
    assert s.scalars(select(cluster_models.DedupJob)).one() is not None
    assert s.scalars(select(enh_models.EnhancerJob)).all() == []
