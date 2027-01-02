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
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.models import canonical, ingestion as ing
from app.workers.normalization_tasks import normalize_listing_callable
from opencareerbazaar_ingestion import FilesystemArtifactStore
from opencareerbazaar_ingestion.contracts import (
    HttpEnvelope,
    RawScrapeResult,
    SourceTrace,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("NORMALIZATION_INTEGRATION_TEST") != "1",
    reason="set NORMALIZATION_INTEGRATION_TEST=1 to run",
)


@pytest.fixture(scope="module")
def engine(throwaway_db):
    """Migrated throwaway ``{dev_db}_e2e_test`` database for this module."""
    return throwaway_db("_e2e_test")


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
            "title": "Staff Engineer",
            "company": "Palantir",
            "description_html": "<p>desc</p>",
            "apply_url": "https://x/apply",
            "posted_at": 1776177179312,
            "location": "Seattle, WA",
            "commitment": "Full-time",
        },
        source_trace=SourceTrace(),
    )
    snapshot = store.put(raw_result)

    with Local() as s:
        portal = ing.IngestionPortal(portal_id="lever-palantir", name="Lever Palantir")
        s.add(portal)
        s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id="abc-e2e",
            canonical_url="https://x/abc-e2e",
            listing_url="https://x/abc-e2e",
        )
        s.add(listing)
        s.flush()
        snap = ing.RawListingSnapshot(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            driver="json_api",
            storage_key=snapshot.storage_key,
            content_hash="sha256:e2e",
            fetched_at=datetime.now(tz=timezone.utc),
        )
        s.add(snap)
        s.flush()
        norm_job = ing.NormalizerJob(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snap.id,
        )
        s.add(norm_job)
        s.commit()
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
        job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)).one()
        assert job.status == "completed"
