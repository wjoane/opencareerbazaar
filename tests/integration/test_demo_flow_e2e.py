"""End-to-end integration test for the documented developer demo flow.

Chains the four dev-stack demo scripts in the same order
``make ingest-demo -> make normalize-demo -> make dedup-demo ->
make enhance-demo`` runs them (enhancement has been the terminal,
post-dedup stage since M21 — see ``app.scripts.enhance_demo``'s
module docstring):

1. ``app.scripts.ingest_demo.main`` against a disposable portal config
   and a :class:`FakeHttpClient` so no real portal is hit;
2. ``app.scripts.normalize_demo.main`` over the queued
   ``normalizer_jobs`` rows the ingestion pass created, which persists
   one pending ``dedup_jobs`` outbox row per completed ``JobVersion``;
3. ``app.scripts.dedup_demo.main`` over the pending ``dedup_jobs``
   rows, which assigns each ``Job`` a cluster and hands off to the
   cluster-keyed ``enhancer_jobs`` outbox (queued, one per cluster);
4. ``app.scripts.enhance_demo.main`` over the queued ``enhancer_jobs``
   rows. The test portal carries no ``enhancement`` block, so every
   row is *skipped* (no LLM call) rather than completed.

The contract verified here is that the *commands* the documentation
points operators at are wired through to real DB + MinIO/S3 state — not
that any single stage's pipeline produces correct outputs, which the
stage-specific e2e tests already cover.

Skip protocol: same as other integration tests in this folder
(``INGESTION_INTEGRATION_TEST=1`` plus a reachable Postgres + MinIO).
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from opencareerbazaar_ingestion import (
    FakeHttpClient,
    S3ArtifactStore,
    boto3_client_from_env,
    load_portal_config,
)

from app.core.config import settings
from app.db import session as db_session
from app.models import canonical, cluster as cluster_models, enhancement, ingestion as ing
from app.scripts import dedup_demo, enhance_demo, ingest_demo, normalize_demo
from app.workers import normalization_tasks
from opencareerbazaar_normalization.enums import NormalizationStatus

pytestmark = pytest.mark.usefixtures("integration_env_or_skip")

_PORTAL_ID = "integration-test-demo-flow"
_PORTAL_YAML = f"""
version: 1
portals:
  - id: {_PORTAL_ID}
    name: Integration Test (Demo Flow)
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      start_urls: ["/v0/postings/demo-flow?mode=json"]
      items_path: "$"
      external_id_path: "id"
      listing_url_path: "hostedUrl"
    scraping:
      driver: json_api
      detail_url_template: "/v0/postings/demo-flow/{{external_id}}?mode=json"
      fields:
        title: "text"
        company: {{ literal: "Demo Flow Co." }}
        description_html: "description"
        location: "categories.location"
        commitment: "categories.commitment"
        apply_url: "applyUrl"
        posted_at: "createdAt"
    normalization:
      fields:
        title:
        - strategy: jsonpath
          path: raw.title
        company_name:
        - strategy: jsonpath
          path: raw.company
        description_html:
        - strategy: jsonpath
          path: raw.description_html
        apply_url:
        - strategy: jsonpath
          path: raw.apply_url
        posted_at:
        - strategy: jsonpath
          path: raw.posted_at
        primary_location:
        - strategy: jsonpath
          path: raw.location
        employment_type:
        - strategy: enum_mapping
          path: raw.commitment
          mapping:
            Full-time: full_time
            Part-time: part_time
            Contract: contract
            Intern: internship
            Internship: internship
"""

_BOARD = [
    {
        "id": "df-1",
        "text": "Demo Flow Engineer",
        "description": "<p>Wire the demos together.</p>",
        "hostedUrl": "https://jobs.lever.co/demo-flow/df-1",
        "applyUrl": "https://jobs.lever.co/demo-flow/df-1/apply",
        "createdAt": 1776177179312,
        "categories": {"location": "Seattle, WA", "commitment": "Full-time"},
    },
    {
        "id": "df-2",
        "text": "Demo Flow Reliability",
        "description": "<p>Keep them passing.</p>",
        "hostedUrl": "https://jobs.lever.co/demo-flow/df-2",
        "applyUrl": "https://jobs.lever.co/demo-flow/df-2/apply",
        "createdAt": 1776177179312,
        "categories": {"location": "Remote", "commitment": "Full-time"},
    },
]


def _passthrough_policy(_portal, http):
    return http


@pytest.fixture(scope="module")
def test_engine(throwaway_db):
    """Module-scoped throwaway database for the demo chain.

    Uses the shared throwaway-DB factory so the canonical rows the demo
    creates (Company, Job, JobVersion, JobCluster) do not pollute the
    developer database; the factory refuses to run against the
    application's configured dev DB.
    """
    return throwaway_db("_demo_flow_e2e")


@pytest.fixture()
def session_factory(test_engine):
    return sessionmaker(bind=test_engine, future=True, autoflush=False)


@pytest.fixture()
def s3_store():
    bucket = os.environ.get("S3_BUCKET_RAW", "opencareerbazaar-raw")
    prefix = "ingestion-demo-flow-e2e"
    client = boto3_client_from_env(
        endpoint_url=os.environ.get("S3_ENDPOINT_URL"),
        region_name=os.environ.get("S3_REGION", "us-east-1"),
        aws_access_key_id=os.environ.get("S3_ACCESS_KEY_ID", "minioadmin"),
        aws_secret_access_key=os.environ.get("S3_SECRET_ACCESS_KEY", "minioadmin"),
        use_ssl=os.environ.get("S3_USE_SSL", "false").lower() == "true",
    )
    try:
        client.create_bucket(Bucket=bucket)
    except Exception:  # noqa: BLE001 - exception class is backend-dependent
        pass
    return S3ArtifactStore(client, bucket=bucket, prefix=prefix)


@pytest.fixture()
def portals_yml(tmp_path: Path) -> Path:
    path = tmp_path / "portals.yml"
    path.write_text(_PORTAL_YAML, encoding="utf-8")
    return path


def _wire_http() -> FakeHttpClient:
    http = FakeHttpClient()
    http.register_json("https://api.lever.co/v0/postings/demo-flow?mode=json", _BOARD)
    for item in _BOARD:
        http.register_json(
            f"https://api.lever.co/v0/postings/demo-flow/{item['id']}?mode=json",
            item,
        )
    return http


def test_demo_flow_chains_ingestion_normalization_dedup_enhancement(
    session_factory, s3_store, portals_yml, tmp_path, monkeypatch
) -> None:
    # 1. Reroute every ``get_session_factory()`` caller (scripts, worker
    #    callables) at the throwaway DB. Patching the singleton in the
    #    session module is enough because both ``app.db`` and the
    #    scripts re-export the same callable.
    monkeypatch.setattr(db_session, "_session_factory", session_factory)

    # 2. Point ``settings.portals_config_path`` at our fake portals.yml
    #    so the scripts pick it up automatically.
    monkeypatch.setattr(settings, "portals_config_path", str(portals_yml))

    # 3. Inject a FakeHttpClient + our test-prefixed S3 store into
    #    ``run_demo`` so no real portal is contacted and artifacts go to
    #    the test-scoped MinIO prefix rather than the local filesystem.
    portal = load_portal_config(portals_yml, env={}).portals[0]
    _real_run_demo = ingest_demo.run_demo

    def _stubbed_run_demo(p, *, mode, session_factory, http, store, spool, policy_factory=None):
        return _real_run_demo(
            p,
            mode=mode,
            session_factory=session_factory,
            http=_wire_http(),
            store=s3_store,
            spool=spool,
            policy_factory=_passthrough_policy,
        )

    monkeypatch.setattr(ingest_demo, "run_demo", _stubbed_run_demo)

    # 4. The normalize step's worker callable falls back to
    #    ``build_raw_artifact_store()``; point it at the same prefix the
    #    ingestion service wrote to.
    monkeypatch.setattr(normalization_tasks, "build_raw_artifact_store", lambda: s3_store)

    # ---- Stage 1: ingestion -------------------------------------------------
    code = ingest_demo.main(["--config", str(portals_yml), "--out", str(tmp_path / "ingestion")])
    assert code == 0, "ingest_demo must succeed against the seeded fake board"

    with session_factory() as s:
        portal_row = s.execute(
            select(ing.IngestionPortal).where(ing.IngestionPortal.portal_id == _PORTAL_ID)
        ).scalar_one()
        norm_jobs = (
            s.execute(
                select(ing.NormalizerJob).where(ing.NormalizerJob.portal_uid == portal_row.id)
            )
            .scalars()
            .all()
        )
        assert len(norm_jobs) == len(_BOARD), (
            "ingest_demo did not enqueue one normalizer_job per scraped listing"
        )
        assert all(nj.status == "queued" for nj in norm_jobs)

    # ---- Stage 2: normalization --------------------------------------------
    code = normalize_demo.main(
        [
            "--portal",
            _PORTAL_ID,
            "--out",
            str(tmp_path / "normalization"),
        ]
    )
    assert code == 0, "normalize_demo must drain the queued normalizer_jobs"

    with session_factory() as s:
        portal_row = s.execute(
            select(ing.IngestionPortal).where(ing.IngestionPortal.portal_id == _PORTAL_ID)
        ).scalar_one()
        # Every job moved out of queued.
        leftover = (
            s.execute(
                select(ing.NormalizerJob).where(
                    ing.NormalizerJob.portal_uid == portal_row.id,
                    ing.NormalizerJob.status == "queued",
                )
            )
            .scalars()
            .all()
        )
        assert leftover == [], "normalize_demo left queued normalizer_jobs behind"

        versions = (
            s.execute(
                select(canonical.JobVersion)
                .join(canonical.Job, canonical.Job.id == canonical.JobVersion.job_id)
                .where(canonical.Job.portal_uid == portal_row.id)
            )
            .scalars()
            .all()
        )
        assert len(versions) == len(_BOARD), (
            "normalize_demo did not produce one JobVersion per listing"
        )

        # Since M21, normalize hands off to deduplication (not enhancement
        # directly): it persists one pending dedup_jobs row per completed
        # JobVersion. The cluster-keyed enhancer_jobs outbox stays empty
        # until dedup runs and assigns a cluster.
        dedup_pending = (
            s.execute(
                select(cluster_models.DedupJob)
                .join(
                    canonical.JobVersion,
                    canonical.JobVersion.id == cluster_models.DedupJob.job_version_id,
                )
                .join(canonical.Job, canonical.Job.id == canonical.JobVersion.job_id)
                .where(
                    canonical.Job.portal_uid == portal_row.id,
                    cluster_models.DedupJob.status == "pending",
                )
            )
            .scalars()
            .all()
        )
        assert len(dedup_pending) == len(_BOARD), (
            "normalize_demo did not produce one pending dedup_jobs row per completed JobVersion"
        )

        enhancer_before_dedup = s.execute(select(enhancement.EnhancerJob)).scalars().all()
        assert enhancer_before_dedup == [], (
            "normalize_demo must not create enhancer_jobs directly; the "
            "deduplication stage owns that handoff"
        )

    # ---- Stage 3: deduplication ---------------------------------------------
    code = dedup_demo.main(
        [
            "--portal",
            _PORTAL_ID,
            "--out",
            str(tmp_path / "deduplication"),
        ]
    )
    assert code == 0, "dedup_demo must drain the pending dedup_jobs"

    cluster_ids: list[uuid.UUID] = []
    with session_factory() as s:
        portal_row = s.execute(
            select(ing.IngestionPortal).where(ing.IngestionPortal.portal_id == _PORTAL_ID)
        ).scalar_one()
        outstanding = (
            s.execute(
                select(cluster_models.DedupJob)
                .join(
                    canonical.JobVersion,
                    canonical.JobVersion.id == cluster_models.DedupJob.job_version_id,
                )
                .join(canonical.Job, canonical.Job.id == canonical.JobVersion.job_id)
                .where(
                    canonical.Job.portal_uid == portal_row.id,
                    cluster_models.DedupJob.status.in_(("pending", "in_progress")),
                )
            )
            .scalars()
            .all()
        )
        assert outstanding == [], "dedup_demo did not finish every pending dedup_jobs row"

        jobs = (
            s.execute(
                select(canonical.Job)
                .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
                .where(
                    canonical.Job.portal_uid == portal_row.id,
                    canonical.JobVersion.is_current.is_(True),
                    canonical.JobVersion.normalization_status == NormalizationStatus.COMPLETED,
                )
            )
            .scalars()
            .unique()
            .all()
        )
        assert all(job.cluster_id is not None for job in jobs), (
            "dedup_demo did not assign cluster_id to every completed Job"
        )
        cluster_ids = [job.cluster_id for job in jobs]
        for cluster_id in set(cluster_ids):
            cluster = s.get_one(cluster_models.JobCluster, cluster_id)
            assert cluster.member_count == cluster_ids.count(cluster_id)

        # dedup_demo hands off to enhancement: one queued enhancer_jobs row
        # per cluster it (re)merged.
        enhancer_queued = (
            s.execute(
                select(enhancement.EnhancerJob).where(
                    enhancement.EnhancerJob.cluster_id.in_(cluster_ids),
                    enhancement.EnhancerJob.status == "queued",
                )
            )
            .scalars()
            .all()
        )
        assert len(enhancer_queued) == len(set(cluster_ids)), (
            "dedup_demo did not produce one queued enhancer_jobs row per cluster"
        )

    # ---- Stage 4: enhancement (terminal since M21) --------------------------
    # enhance_demo has no --portal filter: clusters span portals, and this
    # throwaway database only holds rows for this test's portal.
    code = enhance_demo.main(["--out", str(tmp_path / "enhancement")])
    assert code == 0, "enhance_demo must drain the queued enhancer_jobs"

    with session_factory() as s:
        # The test portal has no enhancement block, so every row is SKIPPED
        # (no LLM call) rather than completed, but none are left pending.
        enhancer_leftover = (
            s.execute(
                select(enhancement.EnhancerJob).where(
                    enhancement.EnhancerJob.cluster_id.in_(cluster_ids),
                    enhancement.EnhancerJob.status.in_(("queued", "in_progress")),
                )
            )
            .scalars()
            .all()
        )
        assert enhancer_leftover == [], "enhance_demo left unfinished enhancer_jobs behind"

    # The script writes its summary artifact under the requested --out.
    assert (tmp_path / "ingestion" / "_summary.json").is_file()
    assert (tmp_path / "normalization" / "_summary.json").is_file()
    assert (tmp_path / "deduplication" / "_summary.json").is_file()
    assert (tmp_path / "enhancement" / "_summary.json").is_file()

    # Sanity: the run_id baked into the ingestion summary parses as a UUID.
    import json

    runs = json.loads((tmp_path / "ingestion" / "_summary.json").read_text())["runs"]
    for run in runs:
        uuid.UUID(run["run_id"])
    _ = portal  # ensure portal config is recognised as used
