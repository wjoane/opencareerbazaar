"""End-to-end normalization against Postgres.

Skips unless ``NORMALIZATION_INTEGRATION_TEST=1`` *and* a postgres
service the dev compose stack speaks to is reachable.

The fixture refuses to run against the application's configured dev
database — it would otherwise drop every table on teardown. Two modes
are supported:

1. ``POSTGRES_URL`` unset (the default): the fixture creates a
   throwaway ``{db}_e2e_test`` database alongside the dev DB using
   the same credentials, runs migrations there, and drops the
   throwaway when the test exits.
2. ``POSTGRES_URL`` set explicitly: the fixture trusts the operator
   to point at a disposable database and does **not** issue a
   downgrade-to-base on teardown. It still refuses to run if the URL
   matches the configured dev DB.

Typical local run from inside the API container:

    make dev-up
    make test-integration
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine.url import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.models import canonical, ingestion as ing
from app.workers.normalization_tasks import normalize_listing_callable
from jobfitengine_ingestion import FilesystemArtifactStore
from jobfitengine_ingestion.contracts import (
    HttpEnvelope,
    RawScrapeResult,
    SourceTrace,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("NORMALIZATION_INTEGRATION_TEST") != "1",
    reason="set NORMALIZATION_INTEGRATION_TEST=1 to run",
)


def _admin_exec(admin_url: str, statement: str) -> None:
    eng = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    try:
        with eng.connect() as conn:
            conn.execute(text(statement))
    finally:
        eng.dispose()


@pytest.fixture(scope="module")
def engine():
    explicit = os.environ.get("POSTGRES_URL")
    if explicit and explicit == settings.database_url:
        pytest.fail(
            "POSTGRES_URL points at the application's configured dev "
            "database; refusing to run because the fixture would drop "
            "every table on teardown. Point POSTGRES_URL at a "
            "throwaway database or unset it to let the fixture create "
            "one automatically."
        )

    teardown_drops_database = False
    admin_url: str | None = None
    test_db: str | None = None

    if explicit:
        url = explicit
    else:
        dev_url = make_url(settings.database_url)
        test_db = f"{dev_url.database}_e2e_test"
        admin_url = str(dev_url.set(database="postgres"))
        url = str(dev_url.set(database=test_db))
        # Recreate is idempotent enough for a test fixture: any prior
        # run that crashed before teardown leaves the throwaway behind,
        # and we want a clean slate.
        _admin_exec(admin_url, f'DROP DATABASE IF EXISTS "{test_db}"')
        _admin_exec(admin_url, f'CREATE DATABASE "{test_db}"')
        teardown_drops_database = True

    eng = create_engine(url)
    cfg = Config()
    cfg.set_main_option("script_location", "apps/api/alembic")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    try:
        yield eng
    finally:
        eng.dispose()
        if teardown_drops_database and admin_url and test_db:
            _admin_exec(admin_url, f'DROP DATABASE IF EXISTS "{test_db}"')


def test_normalization_e2e_against_postgres(engine, tmp_path: Path) -> None:
    Local = sessionmaker(engine)
    store_root = tmp_path / "artifacts"
    store_root.mkdir()
    store = FilesystemArtifactStore(store_root)

    raw_result = RawScrapeResult(
        portal_id="lever-palantir",
        listing_url="https://x/abc-e2e",
        canonical_url="https://x/abc-e2e",
        external_id="abc-e2e",
        driver="json_api",
        fetched_at=datetime(2026, 5, 16, 13, 8, 12, tzinfo=timezone.utc),
        http=HttpEnvelope(status_code=200, final_url="https://x/abc-e2e"),
        content_hash="sha256:e2e",
        raw={
            "title": "Staff Engineer", "company": "Palantir",
            "description_html": "<p>desc</p>",
            "apply_url": "https://x/apply", "posted_at": 1776177179312,
            "location": "Seattle, WA", "commitment": "Full-time",
        },
        source_trace=SourceTrace(),
    )
    snapshot = store.put(raw_result)

    with Local() as s:
        portal = ing.IngestionPortal(portal_id="lever-palantir", name="Lever Palantir")
        s.add(portal); s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id, external_id="abc-e2e",
            canonical_url="https://x/abc-e2e", listing_url="https://x/abc-e2e",
        )
        s.add(listing); s.flush()
        snap = ing.RawListingSnapshot(
            portal_uid=portal.id, source_listing_ref_uid=listing.id,
            driver="json_api", storage_key=snapshot.storage_key,
            content_hash="sha256:e2e",
            fetched_at=datetime.now(tz=timezone.utc),
        )
        s.add(snap); s.flush()
        norm_job = ing.NormalizerJob(
            portal_uid=portal.id, source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snap.id,
        )
        s.add(norm_job); s.commit()
        norm_job_id = norm_job.id

    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=Local,
        artifact_store=store,
        config_path="config/portals.example.yml",
        normalizer_version="0.1.0",
    )

    with Local() as s:
        versions = s.scalars(select(canonical.JobVersion)).all()
        assert len(versions) == 1
        assert versions[0].title == "Staff Engineer"
        assert versions[0].is_current is True
        job = s.scalars(
            select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)
        ).one()
        assert job.status == "completed"
