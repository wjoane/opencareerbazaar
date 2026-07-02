"""Unit tests for ingestion SQLAlchemy models + Alembic migration.

These tests run against an in-memory SQLite database. They verify
schema integrity (the migration applies cleanly, every model can be
created, unique constraints fire) without requiring a live Postgres.
A separate Docker-based integration suite covers Postgres-specific
behaviour.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import (
    IngestionPortal,
    IngestionRun,
    NormalizerJob,
    RawListingSnapshot,
    ScrapeJob,
    SourceListingRef,
)


def _utc(year: int = 2026, month: int = 5, day: int = 15) -> datetime:
    return datetime(year, month, day, 12, 0, tzinfo=timezone.utc)


def _build_engine() -> Engine:
    # in-memory SQLite is per-engine, not per-connection, so we share a
    # connection across sessions in this test by using a file URI with
    # a shared cache. ``StaticPool`` keeps the same in-memory DB alive
    # across multiple connections opened by the engine.
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # SQLite does not enforce foreign keys by default.
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys = ON")
    return engine


@pytest.fixture
def engine() -> Engine:
    return _build_engine()


def test_metadata_create_all_succeeds(engine: Engine) -> None:
    """Smoke test: the model registry yields a complete, internally
    consistent schema."""

    Base.metadata.create_all(engine)
    tables = set(inspect(engine).get_table_names())
    assert {
        "ingestion_portals",
        "ingestion_runs",
        "source_listing_refs",
        "scrape_jobs",
        "raw_listing_snapshots",
        "normalizer_jobs",
    }.issubset(tables)


def test_models_round_trip(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        portal = IngestionPortal(
            portal_id="demo",
            name="Demo Portal",
            enabled=True,
            last_config_hash="sha256:abc",
            created_at=_utc(),
            updated_at=_utc(),
        )
        session.add(portal)
        session.flush()

        run = IngestionRun(
            portal_uid=portal.id,
            mode="full",
            status="running",
            started_at=_utc(),
        )
        session.add(run)
        session.flush()

        listing = SourceListingRef(
            portal_uid=portal.id,
            external_id="abc123",
            canonical_url="https://example.com/jobs/abc123",
            listing_url="https://example.com/jobs/abc123",
            status="active",
            first_seen_at=_utc(),
            last_seen_at=_utc(),
        )
        session.add(listing)
        session.flush()

        scrape = ScrapeJob(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            run_uid=run.id,
            driver="json_api",
            input_ref="https://example.com/jobs/abc123",
            scheduled_at=_utc(),
        )
        session.add(scrape)
        session.flush()

        snapshot = RawListingSnapshot(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            run_uid=run.id,
            scrape_job_uid=scrape.id,
            driver="json_api",
            storage_key="demo/2026/05/15/abc123/snap-1.json",
            content_hash="sha256:deadbeef",
            http_status=200,
            partial=False,
            fetched_at=_utc(),
            created_at=_utc(),
            source_trace={"paths": {"title": "text"}, "partial": False},
        )
        session.add(snapshot)
        session.flush()

        listing.latest_snapshot_uid = snapshot.id
        listing.latest_content_hash = snapshot.content_hash
        session.add(
            NormalizerJob(
                portal_uid=portal.id,
                source_listing_ref_uid=listing.id,
                raw_snapshot_uid=snapshot.id,
                status="queued",
                created_at=_utc(),
            )
        )
        session.commit()

    with Session(engine, future=True) as session:
        loaded = session.query(SourceListingRef).one()
        assert loaded.latest_snapshot is not None
        assert loaded.latest_snapshot.storage_key == (
            "demo/2026/05/15/abc123/snap-1.json"
        )
        assert session.query(NormalizerJob).count() == 1


def test_unique_portal_id(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        session.add(
            IngestionPortal(
                portal_id="dup",
                name="A",
                created_at=_utc(),
                updated_at=_utc(),
            )
        )
        session.commit()
        session.add(
            IngestionPortal(
                portal_id="dup",
                name="B",
                created_at=_utc(),
                updated_at=_utc(),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_unique_listing_per_portal(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        portal = IngestionPortal(
            portal_id="demo",
            name="Demo",
            created_at=_utc(),
            updated_at=_utc(),
        )
        session.add(portal)
        session.flush()

        session.add(
            SourceListingRef(
                portal_uid=portal.id,
                external_id="abc",
                canonical_url="https://example.com/jobs/abc",
                listing_url="https://example.com/jobs/abc",
                first_seen_at=_utc(),
                last_seen_at=_utc(),
            )
        )
        session.commit()

        session.add(
            SourceListingRef(
                portal_uid=portal.id,
                external_id="abc",  # same portal + external_id
                canonical_url="https://example.com/jobs/abc-different",
                listing_url="https://example.com/jobs/abc-different",
                first_seen_at=_utc(),
                last_seen_at=_utc(),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_unique_scrape_job_per_run_listing(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        portal = IngestionPortal(
            portal_id="demo",
            name="Demo",
            created_at=_utc(),
            updated_at=_utc(),
        )
        session.add(portal)
        session.flush()
        run = IngestionRun(portal_uid=portal.id, mode="full", started_at=_utc())
        session.add(run)
        session.flush()
        listing = SourceListingRef(
            portal_uid=portal.id,
            external_id="x",
            canonical_url="https://example.com/jobs/x",
            listing_url="https://example.com/jobs/x",
            first_seen_at=_utc(),
            last_seen_at=_utc(),
        )
        session.add(listing)
        session.flush()
        session.add(
            ScrapeJob(
                portal_uid=portal.id,
                source_listing_ref_uid=listing.id,
                run_uid=run.id,
                driver="json_api",
                input_ref="https://example.com/jobs/x",
                scheduled_at=_utc(),
            )
        )
        session.commit()
        session.add(
            ScrapeJob(
                portal_uid=portal.id,
                source_listing_ref_uid=listing.id,
                run_uid=run.id,
                driver="json_api",
                input_ref="https://example.com/jobs/x",
                scheduled_at=_utc(),
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()


def test_alembic_migration_round_trip(tmp_path) -> None:
    """The shipped migration upgrades to head + downgrades to base.

    Uses a file-backed SQLite database so Alembic can manage its
    ``alembic_version`` table across multiple connections.
    """

    db_path = tmp_path / "alembic.db"
    url = f"sqlite+pysqlite:///{db_path}"

    repo_root = _APPS_API_PATH()
    cfg = Config(str(repo_root / "alembic.ini"))
    cfg.set_main_option("script_location", str(repo_root / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)

    command.upgrade(cfg, "head")

    engine = create_engine(url, future=True)
    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
    assert "ingestion_portals" in tables
    assert "raw_listing_snapshots" in tables

    command.downgrade(cfg, "base")
    with engine.connect() as conn:
        tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
    assert tables == set()


def _APPS_API_PATH():
    from pathlib import Path

    return Path(__file__).resolve().parent.parent


def test_ingestion_portal_has_icon_filename(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        portal = IngestionPortal(
            portal_id="demo-icon",
            name="Demo Icon",
            enabled=True,
            icon_filename="demo.svg",
            created_at=_utc(),
            updated_at=_utc(),
        )
        session.add(portal)
        session.flush()
        assert portal.icon_filename == "demo.svg"


def test_ingestion_portal_icon_filename_nullable(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        portal = IngestionPortal(
            portal_id="demo-no-icon",
            name="Demo No Icon",
            enabled=True,
            created_at=_utc(),
            updated_at=_utc(),
        )
        session.add(portal)
        session.flush()
        assert portal.icon_filename is None


def test_ingestion_run_has_resume_state(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        portal = IngestionPortal(
            portal_id="resume-demo", name="Resume Demo", enabled=True,
            created_at=_utc(), updated_at=_utc(),
        )
        session.add(portal)
        session.flush()
        run = IngestionRun(
            portal_uid=portal.id, mode="full", started_at=_utc(),
            resume_state={"start_url_index": 0, "next_url": "https://example.com/page/2"},
        )
        session.add(run)
        session.flush()
        assert run.resume_state == {"start_url_index": 0, "next_url": "https://example.com/page/2"}


def test_ingestion_run_resume_state_nullable(engine: Engine) -> None:
    Base.metadata.create_all(engine)
    with Session(engine, future=True) as session:
        portal = IngestionPortal(
            portal_id="resume-demo-2", name="Resume Demo 2", enabled=True,
            created_at=_utc(), updated_at=_utc(),
        )
        session.add(portal)
        session.flush()
        run = IngestionRun(portal_uid=portal.id, mode="full", started_at=_utc())
        session.add(run)
        session.flush()
        assert run.resume_state is None


def test_scrape_job_new_columns_default(db):
    portal = IngestionPortal(portal_id="p1", name="P1")
    db.add(portal)
    db.flush()
    ref = SourceListingRef(
        portal_uid=portal.id, external_id="x1",
        canonical_url="https://e/x1", listing_url="https://e/x1",
    )
    db.add(ref)
    db.flush()
    job = ScrapeJob(
        portal_uid=portal.id, source_listing_ref_uid=ref.id,
        driver="json_api", kind="remote", input_ref="https://e/x1",
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    assert job.status == "queued"
    assert job.kind == "remote"
    assert job.input_ref == "https://e/x1"
    assert job.max_attempts == 5
    assert job.available_at is not None
    assert job.lease_expires_at is None


def test_open_job_unique_per_listing(db):
    portal = IngestionPortal(portal_id="p2", name="P2")
    db.add(portal)
    db.flush()
    ref = SourceListingRef(
        portal_uid=portal.id, external_id="x1",
        canonical_url="https://e/x1", listing_url="https://e/x1",
    )
    db.add(ref)
    db.flush()
    db.add(ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id,
                     driver="json_api", kind="remote", input_ref="u"))
    db.commit()
    db.add(ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id,
                     driver="json_api", kind="remote", input_ref="u"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_open_job_index_allows_requeue_after_completion(db):
    portal = IngestionPortal(portal_id="p3", name="P3")
    db.add(portal)
    db.flush()
    ref = SourceListingRef(
        portal_uid=portal.id, external_id="x1",
        canonical_url="https://e/x1", listing_url="https://e/x1",
    )
    db.add(ref)
    db.flush()
    first = ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id,
                      driver="json_api", kind="remote", input_ref="u",
                      status="completed")
    db.add(first)
    db.commit()
    db.add(ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id,
                     driver="json_api", kind="remote", input_ref="u"))
    db.commit()  # no IntegrityError: only one *open* job exists


def test_scrape_job_requires_input_ref(db):
    """input_ref has no default — omitting it must fail the NOT NULL constraint."""
    portal = IngestionPortal(portal_id="p4", name="P4")
    db.add(portal)
    db.flush()
    ref = SourceListingRef(
        portal_uid=portal.id, external_id="x1",
        canonical_url="https://e/x1", listing_url="https://e/x1",
    )
    db.add(ref)
    db.flush()
    db.add(ScrapeJob(portal_uid=portal.id, source_listing_ref_uid=ref.id,
                     driver="json_api", kind="remote"))  # no input_ref
    with pytest.raises(IntegrityError):
        db.commit()


def test_enhancer_job_round_trips():
    import uuid
    from datetime import datetime, timezone

    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker

    from app.db.base import Base
    from app.models import canonical, ingestion as ing
    from jobfitengine_normalization.enums import NormalizationStatus

    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    with Local() as s:
        company = canonical.Company(name_canonical="acme", display_name="Acme")
        s.add(company)
        s.flush()
        job = canonical.Job(
            company_id=company.id, portal_uid=uuid.uuid4(), external_id="x",
            canonical_url="https://x", source_listing_ref_uid=uuid.uuid4(),
            first_seen_at=datetime.now(tz=timezone.utc),
            last_seen_at=datetime.now(tz=timezone.utc),
        )
        # NOTE: Job has FK constraints; for a pure model round-trip we only need
        # a JobVersion id, so insert a minimal version via the model directly.
        s.add(job)
        s.flush()
        version = canonical.JobVersion(
            job_id=job.id, content_hash="sha256:x", normalizer_version="0.1.0",
            normalization_status=NormalizationStatus.COMPLETED,
            normalized_at=datetime.now(tz=timezone.utc), title="T",
            description_markdown="", source_url="https://x",
            fingerprint_hash="fp", fingerprint_loose="fpl",
        )
        s.add(version)
        s.flush()

        s.add(ing.EnhancerJob(job_version_id=version.id))
        s.commit()

        row = s.scalars(select(ing.EnhancerJob)).one()
        assert row.status == "queued"
        assert row.attempts == 0
        assert row.job_version_id == version.id
