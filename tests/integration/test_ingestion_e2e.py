"""End-to-end ingestion integration test (M7 decoupled architecture).

Runs the full M7 stack against the dev compose services:

* Postgres at ``$DATABASE_URL`` (state tables created via Alembic).
* MinIO/S3 at ``$S3_ENDPOINT_URL`` (raw artifacts written through
  ``S3ArtifactStore``).

Real career portals are never contacted: the test injects a
``FakeHttpClient`` into the services so every HTTP fetch resolves
locally. Task functions are invoked synchronously as plain callables —
this exercises the production code path without a running broker.

The test cleans up its own rows + artifacts so it can run repeatedly
against the same Postgres + MinIO without interference.
"""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from opencareerbazaar_ingestion import (
    FakeHttpClient,
    FilesystemSpoolStore,
    S3ArtifactStore,
    boto3_client_from_env,
    load_portal_config,
)
from opencareerbazaar_ingestion.config import RateLimit

import os

from app.db.base import Base  # noqa: F401  (imports register models)
from app.models import (
    IngestionPortal,
    IngestionRun,
    NormalizerJob,
    RawListingSnapshot,
    SourceListingRef,
)
from app.services.ingestion.discovery_run import DiscoveryRunService
from app.services.ingestion.dispatch import ScrapeDispatchService
from app.services.ingestion.scrape_worker import ScrapeWorkerService

pytestmark = pytest.mark.usefixtures("integration_env_or_skip")

_PORTAL_ID = "integration-test-lever"
_PORTAL_YAML = f"""
version: 1
portals:
  - id: {_PORTAL_ID}
    name: Integration Test (Lever)
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      start_urls: ["/v0/postings/integration-test?mode=json"]
      items_path: "$"
      external_id_path: "id"
      listing_url_path: "hostedUrl"
    scraping:
      driver: json_api
      detail_url_template: "/v0/postings/integration-test/{{external_id}}?mode=json"
      fields:
        title: "text"
        company: {{ literal: "Integration Test Co." }}
        description_html: "description"
"""

_BOARD = [
    {
        "id": "int-1",
        "text": "Integration Engineer",
        "description": "<p>Run integration tests.</p>",
        "hostedUrl": "https://jobs.lever.co/integration-test/int-1",
    },
    {
        "id": "int-2",
        "text": "Reliability Engineer",
        "description": "<p>Keep systems up.</p>",
        "hostedUrl": "https://jobs.lever.co/integration-test/int-2",
    },
]


def _passthrough_policy(portal, http):
    return http


def _wire_http() -> FakeHttpClient:
    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/v0/postings/integration-test?mode=json", _BOARD
    )
    for item in _BOARD:
        http.register_json(
            f"https://api.lever.co/v0/postings/integration-test/{item['id']}?mode=json",
            item,
        )
    return http


@pytest.fixture(scope="session")
def s3_settings() -> dict[str, object]:
    return {
        "endpoint_url": os.environ.get("S3_ENDPOINT_URL"),
        "region_name": os.environ.get("S3_REGION", "us-east-1"),
        "aws_access_key_id": os.environ.get("S3_ACCESS_KEY_ID", "minioadmin"),
        "aws_secret_access_key": os.environ.get(
            "S3_SECRET_ACCESS_KEY", "minioadmin"
        ),
        "use_ssl": os.environ.get("S3_USE_SSL", "false").lower() == "true",
        "bucket": os.environ.get("S3_BUCKET_RAW", "opencareerbazaar-raw"),
        "prefix": os.environ.get("INGESTION_ARTIFACT_PREFIX", "ingestion"),
    }


@pytest.fixture(scope="module")
def session_factory(throwaway_db):
    """Sessionmaker bound to an isolated, migrated throwaway database.

    Mirrors the normalization and demo-flow e2e tests by running against a
    disposable ``{dev_db}_ingestion_e2e`` database rather than the shared
    developer DB. Sharing the dev DB previously let an interrupted prior
    run leave open scrape jobs behind, which made later runs enqueue zero
    jobs and fail.
    """
    engine = throwaway_db("_ingestion_e2e")
    return sessionmaker(bind=engine, future=True, autoflush=False, autocommit=False)


@pytest.fixture()
def s3_store(s3_settings):
    client = boto3_client_from_env(
        endpoint_url=s3_settings["endpoint_url"],
        region_name=s3_settings["region_name"],
        aws_access_key_id=s3_settings["aws_access_key_id"],
        aws_secret_access_key=s3_settings["aws_secret_access_key"],
        use_ssl=s3_settings["use_ssl"],
    )
    bucket = s3_settings["bucket"]
    try:
        client.create_bucket(Bucket=bucket)
    except Exception:  # noqa: BLE001 - exception class depends on backend
        pass
    return S3ArtifactStore(client, bucket=bucket, prefix=s3_settings["prefix"])


@pytest.fixture()
def portal(tmp_path: Path):
    cfg_path = tmp_path / "portals.yml"
    cfg_path.write_text(_PORTAL_YAML, encoding="utf-8")
    return load_portal_config(cfg_path, env={}).portals[0]


@contextmanager
def _cleanup_after(session_factory, portal_id: str):
    """Delete every row this test inserts so reruns stay clean.

    Cleanup runs in a ``finally`` so a test failure still leaves the shared,
    module-scoped throwaway database clean for the next test in this module —
    otherwise a failing test's leftover portal/listing rows make the next
    test's discovery run see them as already-known and enqueue nothing.
    """
    try:
        yield
    finally:
        with session_factory() as session:
            row = session.execute(
                select(IngestionPortal).where(IngestionPortal.portal_id == portal_id)
            ).scalar_one_or_none()
            if row is not None:
                session.delete(row)
                session.commit()


def test_full_run_persists_to_postgres_and_minio(
    session_factory, s3_store, portal, tmp_path
) -> None:
    """M7 flow: discovery → dispatch → worker writes snapshots to Postgres + MinIO."""
    when = datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc)
    spool = FilesystemSpoolStore(tmp_path / "spool")
    http = _wire_http()

    discovery = DiscoveryRunService(
        session_factory=session_factory,
        http=http,
        spool=spool,
        clock=lambda: when,
        policy_factory=_passthrough_policy,
    )

    dispatched_ids: list[uuid.UUID] = []
    # Use a higher concurrency limit than the portal default (1) so all jobs
    # are dispatched in a single pass without waiting for in-flight counts to drop.
    portal_unlimited = portal.model_copy(
        update={"rate_limit": RateLimit(requests_per_minute=60, concurrency=10)}
    )
    dispatcher = ScrapeDispatchService(
        session_factory=session_factory,
        send=dispatched_ids.append,
        clock=lambda: when,
        lease_seconds=600,
    )

    worker = ScrapeWorkerService(
        session_factory=session_factory,
        http=http,
        store=s3_store,
        spool=spool,
        clock=lambda: when,
        policy_factory=_passthrough_policy,
        worker_id="test-worker",
        max_attempts=5,
    )

    with _cleanup_after(session_factory, _PORTAL_ID):
        summary = discovery.run_for_portal(portal, mode="full")
        assert summary.discovered == 2
        assert summary.enqueued == 2

        dispatcher.dispatch([portal_unlimited])
        assert len(dispatched_ids) == 2

        for job_id in dispatched_ids:
            worker.run_one(job_id, portal)

        with session_factory() as session:
            portal_row = session.execute(
                select(IngestionPortal).where(
                    IngestionPortal.portal_id == _PORTAL_ID
                )
            ).scalar_one()
            run_rows = session.scalars(
                select(IngestionRun).where(IngestionRun.portal_uid == portal_row.id)
            ).all()
            assert len(run_rows) == 1
            assert run_rows[0].listings_discovered == 2
            assert run_rows[0].listings_enqueued == 2

            listing_rows = session.scalars(
                select(SourceListingRef).where(
                    SourceListingRef.portal_uid == portal_row.id
                )
            ).all()
            assert {r.external_id for r in listing_rows} == {"int-1", "int-2"}

            snap_rows = session.scalars(
                select(RawListingSnapshot).where(
                    RawListingSnapshot.portal_uid == portal_row.id
                )
            ).all()
            assert len(snap_rows) == 2

            norm_rows = session.scalars(
                select(NormalizerJob).where(
                    NormalizerJob.portal_uid == portal_row.id
                )
            ).all()
            assert len(norm_rows) == 2

            for snap_row in snap_rows:
                result = s3_store.get(snap_row.storage_key)
                assert result.external_id == snap_row.storage_key.split("/")[-2]
                assert result.content_hash == snap_row.content_hash


def test_celery_task_callable_runs_end_to_end(
    session_factory, s3_store, portal, monkeypatch, tmp_path
) -> None:
    """Invoke M7 tasks as plain callables to exercise the full task wrapper path.

    Bypasses the broker — no Redis required — but calls the real task functions
    (``run_portal_full_discovery``, ``scrape_listing``) with pre-wired service
    instances injected via monkeypatch. The dispatch step runs inline without
    Celery so scrape_listing can be called synchronously.
    """
    cfg_path = tmp_path / "portals.yml"
    cfg_path.write_text(_PORTAL_YAML, encoding="utf-8")

    from app.core.config import settings
    from app.db import session as db_session
    monkeypatch.setattr(settings, "portals_config_path", str(cfg_path))
    # scrape_listing's _portal_id_for_job() reaches for the module-level
    # get_session_factory() singleton directly rather than going through
    # build_scrape_worker()/build_discovery_service() (which we monkeypatch
    # below), so it must be pointed at the same throwaway database or it
    # looks the job up in the dev database and finds nothing.
    monkeypatch.setattr(db_session, "_session_factory", session_factory)

    when = datetime(2026, 5, 15, 13, 0, tzinfo=timezone.utc)
    spool = FilesystemSpoolStore(tmp_path / "spool")
    http = _wire_http()

    discovery_svc = DiscoveryRunService(
        session_factory=session_factory,
        http=http,
        spool=spool,
        clock=lambda: when,
        policy_factory=_passthrough_policy,
    )
    worker_svc = ScrapeWorkerService(
        session_factory=session_factory,
        http=http,
        store=s3_store,
        spool=spool,
        clock=lambda: when,
        policy_factory=_passthrough_policy,
        worker_id="test-worker",
        max_attempts=5,
    )

    import app.workers.ingestion_tasks as tasks
    monkeypatch.setattr(tasks, "build_discovery_service", lambda: discovery_svc)
    monkeypatch.setattr(tasks, "build_scrape_worker", lambda **_: worker_svc)

    portal_unlimited = portal.model_copy(
        update={"rate_limit": RateLimit(requests_per_minute=60, concurrency=10)}
    )

    with _cleanup_after(session_factory, _PORTAL_ID):
        result = tasks.run_portal_full_discovery.run(_PORTAL_ID)
        assert result["portal_id"] == _PORTAL_ID
        assert result["discovered"] == 2
        assert result["enqueued"] == 2
        uuid.UUID(result["run_id"])

        # Dispatch inline (no Celery broker needed) and scrape each job.
        dispatched_ids: list[uuid.UUID] = []
        ScrapeDispatchService(
            session_factory=session_factory,
            send=dispatched_ids.append,
            clock=lambda: when,
            lease_seconds=600,
        ).dispatch([portal_unlimited])
        assert len(dispatched_ids) == 2

        for job_id in dispatched_ids:
            tasks.scrape_listing.run(str(job_id))

        with session_factory() as session:
            portal_row = session.execute(
                select(IngestionPortal).where(
                    IngestionPortal.portal_id == _PORTAL_ID
                )
            ).scalar_one()
            snap_rows = session.scalars(
                select(RawListingSnapshot).where(
                    RawListingSnapshot.portal_uid == portal_row.id
                )
            ).all()
            assert len(snap_rows) == 2
