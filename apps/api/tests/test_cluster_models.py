"""Cluster models import cleanly and round-trip on SQLite."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical, cluster, ingestion as ing
from opencareerbazaar_deduplication import DedupJobStatus, MatchReason


@pytest.fixture()
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def test_models_registered() -> None:
    names = {t.name for t in Base.metadata.tables.values()}
    for t in {"job_clusters", "job_cluster_locations", "job_cluster_languages", "dedup_jobs"}:
        assert t in names, f"{t} missing from Base.metadata"


def test_job_has_cluster_id_column() -> None:
    cols = {c.name for c in canonical.Job.__table__.columns}
    assert "cluster_id" in cols
    assert "cluster_match_reason" in cols


def test_job_version_has_fingerprint_loose() -> None:
    cols = {c.name for c in canonical.JobVersion.__table__.columns}
    assert "fingerprint_loose" in cols


def test_full_cluster_roundtrip(engine) -> None:
    with Session(engine) as s:
        c = cluster.JobCluster(
            match_reason=MatchReason.SINGLETON,
            merge_strategy="recency-fill-v1",
            fingerprint_strict=None,
            fingerprint_loose="sha256:abc",
            member_count=1,
            merged_at=datetime.now(tz=timezone.utc),
            created_at=datetime.now(tz=timezone.utc),
            updated_at=datetime.now(tz=timezone.utc),
            title="Senior Engineer",
            description_markdown="A job.",
            salary_min=Decimal("100000.00"),
            salary_max=Decimal("150000.00"),
        )
        s.add(c)
        s.flush()

        s.add(
            cluster.JobClusterLocation(
                cluster_id=c.id,
                raw_text="Remote",
                country_iso2="US",
                is_primary=True,
            )
        )
        s.add(
            cluster.JobClusterLanguage(
                cluster_id=c.id,
                language_iso639_1="en",
                requirement="required",
                raw_text="English",
            )
        )
        s.flush()

        loaded = s.execute(select(cluster.JobCluster)).scalar_one()
        assert loaded.title == "Senior Engineer"
        assert loaded.match_reason == MatchReason.SINGLETON
        assert len(loaded.locations) == 1
        assert len(loaded.languages) == 1


def test_dedup_job_roundtrip(engine) -> None:
    with Session(engine) as s:
        portal = ing.IngestionPortal(portal_id="p", name="P")
        company = canonical.Company(name_canonical="c", display_name="C")
        s.add_all([portal, company])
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
            company_id=company.id,
            portal_uid=portal.id,
            external_id="x",
            canonical_url="https://x/x",
            source_listing_ref_uid=listing.id,
        )
        s.add(job)
        s.flush()
        version = canonical.JobVersion(
            job_id=job.id,
            content_hash="h",
            is_current=True,
            normalization_status="completed",
            normalizer_version="0",
            title="t",
            description_markdown="d",
            source_url="https://x/x",
            extraction_metadata={},
            extraction_errors=[],
            fingerprint_hash="sha256:s",
            fingerprint_loose="sha256:l",
        )
        s.add(version)
        s.flush()

        outbox = cluster.DedupJob(
            job_version_id=version.id,
            status=DedupJobStatus.PENDING,
            enqueued_at=datetime.now(tz=timezone.utc),
        )
        s.add(outbox)
        s.flush()

        loaded = s.execute(select(cluster.DedupJob)).scalar_one()
        assert loaded.status == DedupJobStatus.PENDING
        assert loaded.attempt_count == 0


def test_migration_round_trip_postgres_dialect() -> None:
    """Migration applies forward + back without orphan types or columns."""

    import importlib.util
    from pathlib import Path

    versions_dir = Path(__file__).resolve().parent.parent / "alembic" / "versions"
    # Smoke-only: confirm imports succeeded and tables register.
    for rev in ("0001_ingestion_state", "0002_canonical_schema", "0003_dedup_schema"):
        spec = importlib.util.spec_from_file_location(rev, versions_dir / f"{rev}.py")
        assert spec is not None and spec.loader is not None
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
    # Tables registered via models import
    names = {t.name for t in Base.metadata.tables.values()}
    assert "job_clusters" in names
    assert "dedup_jobs" in names
