"""End-to-end ingestion integration test.

Runs the full ingestion stack against the dev compose services:

* Postgres at ``$DATABASE_URL`` (state tables created via Alembic).
* MinIO/S3 at ``$S3_ENDPOINT_URL`` (raw artifacts written through the
  ``S3ArtifactStore``).

Real career portals are never contacted: the test injects a
``FakeHttpClient`` into the service so every HTTP fetch resolves
locally. The Celery task functions are invoked synchronously (their
plain Python callable) — that exercises the production code path
without requiring a running worker / broker.

The test cleans up its own rows + artifacts so it can run repeatedly
against the same Postgres + MinIO without interference.
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from alembic import command
from alembic.config import Config

from jobfitengine_ingestion import (
    FakeHttpClient,
    S3ArtifactStore,
    boto3_client_from_env,
    load_portal_config,
)

from app.db.base import Base  # noqa: F401  (imports register models)
from app.models import (
    IngestionPortal,
    IngestionRun,
    NormalizerJob,
    RawListingSnapshot,
    SourceListingRef,
)
from app.services.ingestion.service import IngestionService

pytestmark = pytest.mark.usefixtures("integration_env_or_skip")

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_PORTAL_ID = "integration-test-lever"
_PORTAL_YAML = f"""
version: 1
portals:
  - id: {_PORTAL_ID}
    name: Integration Test (Lever)
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      full:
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
def database_url() -> str:
    return os.environ["DATABASE_URL"]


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
        "bucket": os.environ.get("S3_BUCKET_RAW", "jobfitengine-raw"),
        "prefix": os.environ.get("INGESTION_ARTIFACT_PREFIX", "ingestion"),
    }


@pytest.fixture(scope="session")
def alembic_migrations_applied(database_url) -> None:
    cfg = Config(str(_REPO_ROOT / "apps" / "api" / "alembic.ini"))
    cfg.set_main_option(
        "script_location", str(_REPO_ROOT / "apps" / "api" / "alembic")
    )
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


@pytest.fixture()
def session_factory(alembic_migrations_applied, database_url):
    engine = create_engine(database_url, future=True)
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
    # Create the bucket idempotently. MinIO returns BucketAlreadyOwnedByYou.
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
    """Delete every row this test inserts so reruns stay clean."""

    yield
    with session_factory() as session:
        row = session.execute(
            select(IngestionPortal).where(IngestionPortal.portal_id == portal_id)
        ).scalar_one_or_none()
        if row is not None:
            # Cascade deletes wipe runs + listing refs + snapshots + jobs.
            session.delete(row)
            session.commit()


def test_full_run_persists_to_postgres_and_minio(
    session_factory, s3_store, portal, s3_settings
) -> None:
    when = datetime(2026, 5, 15, 12, 0, tzinfo=timezone.utc)
    svc = IngestionService(
        session_factory=session_factory,
        http=_wire_http(),
        store=s3_store,
        clock=lambda: when,
        policy_factory=_passthrough_policy,
    )

    with _cleanup_after(session_factory, _PORTAL_ID):
        summary = svc.run_full_for_portal(portal)
        assert summary.status == "completed"
        assert summary.discovered == 2
        assert summary.scraped == 2
        assert summary.failed == 0

        with session_factory() as session:
            portal_row = session.execute(
                select(IngestionPortal).where(
                    IngestionPortal.portal_id == _PORTAL_ID
                )
            ).scalar_one()
            run_rows = (
                session.execute(
                    select(IngestionRun).where(
                        IngestionRun.portal_uid == portal_row.id
                    )
                )
                .scalars()
                .all()
            )
            assert len(run_rows) == 1
            assert run_rows[0].listings_scraped == 2

            listing_rows = (
                session.execute(
                    select(SourceListingRef).where(
                        SourceListingRef.portal_uid == portal_row.id
                    )
                )
                .scalars()
                .all()
            )
            assert {r.external_id for r in listing_rows} == {"int-1", "int-2"}

            snap_rows = (
                session.execute(
                    select(RawListingSnapshot).where(
                        RawListingSnapshot.portal_uid == portal_row.id
                    )
                )
                .scalars()
                .all()
            )
            assert len(snap_rows) == 2

            norm_rows = (
                session.execute(
                    select(NormalizerJob).where(
                        NormalizerJob.portal_uid == portal_row.id
                    )
                )
                .scalars()
                .all()
            )
            assert len(norm_rows) == 2

            # Every snapshot resolves to a real object in MinIO.
            for snap_row in snap_rows:
                result = s3_store.get(snap_row.storage_key)
                assert result.external_id == snap_row.storage_key.split("/")[-2]
                assert result.content_hash == snap_row.content_hash


def test_celery_task_callable_runs_end_to_end(
    session_factory, s3_store, portal, monkeypatch, tmp_path
) -> None:
    """Invoke ``run_portal_full_scan`` via its underlying Python callable.

    Bypasses the broker — we don't need Redis live for this test — but
    exercises the real task wrapper, including the ``_find_portal``
    config load and the ``build_ingestion_service`` factory hook.
    """

    cfg_path = tmp_path / "portals.yml"
    cfg_path.write_text(_PORTAL_YAML, encoding="utf-8")

    # Point settings at our test config + at our pre-built service.
    from app.core.config import settings

    monkeypatch.setattr(settings, "portals_config_path", str(cfg_path))

    when = datetime(2026, 5, 15, 13, 0, tzinfo=timezone.utc)
    svc = IngestionService(
        session_factory=session_factory,
        http=_wire_http(),
        store=s3_store,
        clock=lambda: when,
        policy_factory=_passthrough_policy,
    )
    import app.workers.ingestion_tasks as tasks

    monkeypatch.setattr(tasks, "build_ingestion_service", lambda: svc)

    with _cleanup_after(session_factory, _PORTAL_ID):
        # ``celery_app.task`` returns a Task object — its ``.run`` invokes
        # the underlying function in-process.
        result = tasks.run_portal_full_scan.run(_PORTAL_ID)

        assert result["status"] == "completed"
        assert result["portal_id"] == _PORTAL_ID
        assert result["scraped"] == 2
        # The returned run_id parses as a UUID.
        uuid.UUID(result["run_id"])
