"""Admin pipeline-stats service + router tests (M24).

Seeds a two-portal fixture that exercises every filter path:

* portal A, run RA1 (completed): ref A1 scraped+normalized into job JA
  (cluster C1, dedup done), ref A2 failed scrape; run RA2 (running) with
  a queued scrape for ref A3.
* portal B, run RB1 (failed): refs B1/B2 scraped; NB queued, NB2 failed;
  jobs JB (cluster C1 — the cross-portal cluster) and JB2 (cluster C2).

Cluster C1 has members from both portals, so its enhancer job must show
up under either portal filter ("clusters touching the portal").
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.main import app
from app.models.canonical import Company, Job, JobVersion
from app.models.cluster import DedupJob, JobCluster
from app.models.enhancement import EnhancerJob
from app.models.ingestion import (
    IngestionPortal,
    IngestionRun,
    NormalizerJob,
    RawListingSnapshot,
    ScrapeJob,
    SourceListingRef,
)
from app.services.admin.pipeline_stats import PipelineStatsService
from opencareerbazaar_deduplication import DedupJobStatus, MatchReason
from opencareerbazaar_normalization import NormalizationStatus

from _support import create_authenticated_client

_WHEN = datetime(2026, 7, 7, tzinfo=timezone.utc)


@dataclass
class Seed:
    portal_a: IngestionPortal
    portal_b: IngestionPortal
    run_a1: IngestionRun
    run_a2: IngestionRun
    run_b1: IngestionRun


def _ref(portal: IngestionPortal, external_id: str, status: str) -> SourceListingRef:
    return SourceListingRef(
        portal_uid=portal.id,
        external_id=external_id,
        status=status,
        canonical_url=f"https://x/{portal.portal_id}/{external_id}",
        listing_url=f"https://x/{portal.portal_id}/{external_id}",
    )


def _scrape(portal, ref, run, status: str) -> ScrapeJob:
    return ScrapeJob(
        portal_uid=portal.id,
        source_listing_ref_uid=ref.id,
        run_uid=run.id,
        driver="json_api",
        status=status,
        kind="remote",
        input_ref="https://x/in",
    )


def _snapshot(portal, ref, run) -> RawListingSnapshot:
    return RawListingSnapshot(
        portal_uid=portal.id,
        source_listing_ref_uid=ref.id,
        run_uid=run.id,
        driver="json_api",
        storage_key=f"raw/{ref.external_id}",
        content_hash=f"hash-{ref.external_id}",
        fetched_at=_WHEN,
    )


def _job(company, portal, ref, cluster) -> Job:
    return Job(
        company_id=company.id,
        portal_uid=portal.id,
        external_id=ref.external_id,
        canonical_url=ref.canonical_url,
        source_listing_ref_uid=ref.id,
        cluster_id=cluster.id,
    )


def _version(job, snapshot) -> JobVersion:
    return JobVersion(
        job_id=job.id,
        raw_snapshot_uid=snapshot.id,
        content_hash=snapshot.content_hash,
        is_current=True,
        fingerprint_hash=f"fp-{snapshot.content_hash}",
        fingerprint_loose=f"fpl-{snapshot.content_hash}",
        normalization_status=NormalizationStatus.COMPLETED,
        normalizer_version="test",
        title="T",
        description_markdown="D",
        source_url="https://x/src",
    )


def _cluster() -> JobCluster:
    return JobCluster(
        match_reason=MatchReason.FINGERPRINT_STRICT,
        merge_strategy="test",
        fingerprint_loose="fp",
        title="T",
        description_markdown="D",
    )


@pytest.fixture()
def seed(db: Session) -> Seed:
    portal_a = IngestionPortal(portal_id="portal-a", name="Portal A")
    portal_b = IngestionPortal(portal_id="portal-b", name="Portal B")
    db.add_all([portal_a, portal_b])
    db.flush()

    run_a1 = IngestionRun(
        portal_uid=portal_a.id,
        mode="full",
        status="completed",
        started_at=_WHEN,
        pages_crawled=2,
        page_stats=[
            {
                "index": 0,
                "url": "https://x/a?page=1",
                "listings_new": 2,
                "fetched_at": _WHEN.isoformat(),
            },
            {
                "index": 1,
                "url": "https://x/a?page=2",
                "listings_new": 0,
                "fetched_at": _WHEN.isoformat(),
            },
        ],
    )
    run_a2 = IngestionRun(
        portal_uid=portal_a.id,
        mode="incremental",
        status="running",
        started_at=_WHEN.replace(hour=6),
    )
    run_b1 = IngestionRun(
        portal_uid=portal_b.id,
        mode="full",
        status="failed",
        started_at=_WHEN,
    )
    db.add_all([run_a1, run_a2, run_b1])
    db.flush()

    ref_a1, ref_a2, ref_a3 = (
        _ref(portal_a, "a1", "active"),
        _ref(portal_a, "a2", "inactive"),
        _ref(portal_a, "a3", "active"),
    )
    ref_b1, ref_b2 = (
        _ref(portal_b, "b1", "active"),
        _ref(portal_b, "b2", "possibly_inactive"),
    )
    db.add_all([ref_a1, ref_a2, ref_a3, ref_b1, ref_b2])
    db.flush()

    db.add_all(
        [
            _scrape(portal_a, ref_a1, run_a1, "completed"),
            _scrape(portal_a, ref_a2, run_a1, "failed"),
            _scrape(portal_a, ref_a3, run_a2, "queued"),
            _scrape(portal_b, ref_b1, run_b1, "completed"),
            _scrape(portal_b, ref_b2, run_b1, "completed"),
        ]
    )
    snap_a1 = _snapshot(portal_a, ref_a1, run_a1)
    snap_b1 = _snapshot(portal_b, ref_b1, run_b1)
    snap_b2 = _snapshot(portal_b, ref_b2, run_b1)
    db.add_all([snap_a1, snap_b1, snap_b2])
    db.flush()

    db.add_all(
        [
            NormalizerJob(
                portal_uid=portal_a.id,
                source_listing_ref_uid=ref_a1.id,
                raw_snapshot_uid=snap_a1.id,
                status="completed",
            ),
            NormalizerJob(
                portal_uid=portal_b.id,
                source_listing_ref_uid=ref_b1.id,
                raw_snapshot_uid=snap_b1.id,
                status="queued",
            ),
            NormalizerJob(
                portal_uid=portal_b.id,
                source_listing_ref_uid=ref_b2.id,
                raw_snapshot_uid=snap_b2.id,
                status="failed",
            ),
        ]
    )

    company = Company(name_canonical="acme", display_name="Acme", match_key="acme")
    cluster_1, cluster_2 = _cluster(), _cluster()
    db.add_all([company, cluster_1, cluster_2])
    db.flush()

    job_a = _job(company, portal_a, ref_a1, cluster_1)
    job_b = _job(company, portal_b, ref_b1, cluster_1)
    job_b2 = _job(company, portal_b, ref_b2, cluster_2)
    db.add_all([job_a, job_b, job_b2])
    db.flush()

    version_a = _version(job_a, snap_a1)
    version_b = _version(job_b, snap_b1)
    version_b2 = _version(job_b2, snap_b2)
    db.add_all([version_a, version_b, version_b2])
    db.flush()

    db.add_all(
        [
            DedupJob(job_version_id=version_a.id, status=DedupJobStatus.DONE),
            DedupJob(job_version_id=version_b.id, status=DedupJobStatus.FAILED),
            DedupJob(job_version_id=version_b2.id, status=DedupJobStatus.PENDING),
            EnhancerJob(cluster_id=cluster_1.id, status="completed"),
            EnhancerJob(cluster_id=cluster_2.id, status="queued"),
        ]
    )
    db.commit()
    return Seed(portal_a=portal_a, portal_b=portal_b, run_a1=run_a1, run_a2=run_a2, run_b1=run_b1)


def test_summary_unfiltered_counts_every_stage(db: Session, seed: Seed) -> None:
    summary = PipelineStatsService(db).stage_summaries()
    assert summary.listing_statuses == {"active": 3, "inactive": 1, "possibly_inactive": 1}
    assert summary.run_statuses == {"completed": 1, "running": 1, "failed": 1}
    assert summary.scrape_statuses == {"completed": 3, "failed": 1, "queued": 1}
    assert summary.normalizer_statuses == {"completed": 1, "queued": 1, "failed": 1}
    assert summary.dedup_statuses == {"done": 1, "failed": 1, "pending": 1}
    assert summary.enhancer_statuses == {"completed": 1, "queued": 1}


def test_summary_portal_filter_scopes_every_stage(db: Session, seed: Seed) -> None:
    summary = PipelineStatsService(db).stage_summaries(portal_uid=seed.portal_a.id)
    assert summary.listing_statuses == {"active": 2, "inactive": 1}
    assert summary.run_statuses == {"completed": 1, "running": 1}
    assert summary.scrape_statuses == {"completed": 1, "failed": 1, "queued": 1}
    assert summary.normalizer_statuses == {"completed": 1}
    assert summary.dedup_statuses == {"done": 1}
    # Cluster C1 spans both portals; its enhancer job counts under A too.
    assert summary.enhancer_statuses == {"completed": 1}


def test_summary_portal_filter_counts_cross_portal_cluster_on_both_sides(
    db: Session, seed: Seed
) -> None:
    summary = PipelineStatsService(db).stage_summaries(portal_uid=seed.portal_b.id)
    assert summary.enhancer_statuses == {"completed": 1, "queued": 1}
    assert summary.dedup_statuses == {"failed": 1, "pending": 1}


def test_summary_run_filter_scopes_every_stage(db: Session, seed: Seed) -> None:
    summary = PipelineStatsService(db).stage_summaries(run_uid=seed.run_a1.id)
    assert summary.listing_statuses == {"active": 1, "inactive": 1}
    assert summary.run_statuses == {"completed": 1}
    assert summary.scrape_statuses == {"completed": 1, "failed": 1}
    assert summary.normalizer_statuses == {"completed": 1}
    assert summary.dedup_statuses == {"done": 1}
    assert summary.enhancer_statuses == {"completed": 1}


@pytest.fixture()
def admin_client(db: Session) -> TestClient:
    """Create an authenticated TestClient with an admin user session."""
    from app.models.auth import UserRole

    client = create_authenticated_client(db, email="admin@example.com", role=UserRole.ADMIN)
    try:
        yield client
    finally:
        app.dependency_overrides.clear()


def _get(client: TestClient, path: str):
    """GET request using authenticated client."""
    return client.get(path)


def test_admin_endpoints_reject_missing_session(db: Session) -> None:
    """Admin endpoints return 401 without a valid session."""
    app.dependency_overrides[get_session] = lambda: db
    try:
        unauthenticated_client = TestClient(app)
        assert unauthenticated_client.get("/api/v1/admin/portals").status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_admin_endpoints_reject_non_admin_user(db: Session) -> None:
    """Admin endpoints return 403 for non-admin users."""
    client = create_authenticated_client(db, email="user@example.com")
    try:
        assert client.get("/api/v1/admin/portals").status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_portals_endpoint_includes_latest_run(admin_client: TestClient, seed: Seed) -> None:
    body = _get(admin_client, "/api/v1/admin/portals").json()
    by_slug = {p["portal_id"]: p for p in body["portals"]}
    assert by_slug["portal-a"]["last_run_status"] == "running"  # RA2 is newest
    assert by_slug["portal-b"]["last_run_status"] == "failed"


def test_runs_endpoint_lists_portal_runs_with_page_counts(
    admin_client: TestClient, seed: Seed
) -> None:
    body = _get(admin_client, f"/api/v1/admin/portals/{seed.portal_a.id}/runs").json()
    assert [r["mode"] for r in body["runs"]] == ["incremental", "full"]
    assert body["runs"][1]["pages_crawled"] == 2
    assert body["runs"][1]["listings_discovered"] == 0


def test_run_pages_endpoint_returns_page_stats(admin_client: TestClient, seed: Seed) -> None:
    body = _get(admin_client, f"/api/v1/admin/runs/{seed.run_a1.id}/pages").json()
    assert body["run_id"] == str(seed.run_a1.id)
    assert [p["listings_new"] for p in body["pages"]] == [2, 0]
    assert body["pages"][0]["url"] == "https://x/a?page=1"


def test_run_pages_endpoint_404s_on_unknown_run(admin_client: TestClient) -> None:
    response = _get(admin_client, f"/api/v1/admin/runs/{uuid.uuid4()}/pages")
    assert response.status_code == 404


def test_summary_endpoint_serves_filtered_counts(admin_client: TestClient, seed: Seed) -> None:
    response = _get(
        admin_client,
        f"/api/v1/admin/pipeline/summary?portal_uid={seed.portal_a.id}",
    )
    assert response.status_code == 200
    assert response.json()["dedup_statuses"] == {"done": 1}
