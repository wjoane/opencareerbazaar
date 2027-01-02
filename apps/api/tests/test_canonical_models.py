"""Canonical models import cleanly and Base.metadata picks them up."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical


@pytest.fixture()
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def test_models_registered() -> None:
    names = {t.name for t in Base.metadata.tables.values()}
    for t in {"companies", "jobs", "job_versions", "job_locations", "job_languages"}:
        assert t in names, f"{t} missing from Base.metadata"


def test_full_insert_roundtrip(engine) -> None:
    with Session(engine) as s:
        company = canonical.Company(
            name_canonical="palantir",
            display_name="Palantir",
        )
        s.add(company)
        s.flush()

        portal_uid = uuid.uuid4()
        from app.models import ingestion as ing

        portal = ing.IngestionPortal(id=portal_uid, portal_id="lever-x", name="Lever X")
        s.add(portal)

        listing_ref = ing.SourceListingRef(
            portal_uid=portal_uid,
            external_id="abc-123",
            canonical_url="https://x/abc-123",
            listing_url="https://x/abc-123",
        )
        s.add(listing_ref)
        s.flush()

        job = canonical.Job(
            company_id=company.id,
            portal_uid=portal_uid,
            external_id="abc-123",
            canonical_url="https://x/abc-123",
            source_listing_ref_uid=listing_ref.id,
            first_seen_at=datetime.now(tz=timezone.utc),
            last_seen_at=datetime.now(tz=timezone.utc),
        )
        s.add(job)
        s.flush()

        version = canonical.JobVersion(
            job_id=job.id,
            content_hash="sha256:abc",
            normalizer_version="0.1.0",
            normalization_status="completed",
            normalized_at=datetime.now(tz=timezone.utc),
            is_current=True,
            title="Senior Engineer",
            description_markdown="hello",
            source_url="https://x/abc-123",
            extraction_metadata={},
            extraction_errors=[],
            fingerprint_hash="sha256:fp",
            fingerprint_loose="sha256:lp",
        )
        s.add(version)
        s.flush()

        s.add(
            canonical.JobLocation(
                job_version_id=version.id,
                raw_text="Anywhere in the World",
                is_primary=True,
            )
        )
        s.add(
            canonical.JobLanguage(
                job_version_id=version.id,
                language_iso639_1="en",
                requirement="required",
                raw_text="English required",
            )
        )
        s.commit()

        loaded = s.get(canonical.JobVersion, version.id)
        assert loaded is not None
        assert loaded.title == "Senior Engineer"
        assert loaded.locations[0].raw_text == "Anywhere in the World"
        assert loaded.languages[0].language_iso639_1 == "en"


def test_migration_applies_and_creates_canonical_tables(tmp_path) -> None:
    """Apply the canonical migration to a file-backed SQLite DB and verify tables."""

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    db_url = f"sqlite:///{tmp_path}/test.db"

    cfg = Config()
    cfg.set_main_option("script_location", "alembic")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    eng = create_engine(db_url)
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    for t in {"companies", "jobs", "job_versions", "job_locations", "job_languages"}:
        assert t in tables, f"{t} not created by migration"

    command.downgrade(cfg, "0001_ingestion_state")
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    for t in {"companies", "jobs", "job_versions", "job_locations", "job_languages"}:
        assert t not in tables, f"{t} not dropped by downgrade"
