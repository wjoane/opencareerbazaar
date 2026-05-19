"""End-to-end dedup test against a real Postgres instance.

Skipped unless DEDUP_INTEGRATION_TEST=1 is set, mirroring the
NORMALIZATION_INTEGRATION_TEST gate already used by
test_normalization_e2e.py. Run with:

  NORMALIZATION_INTEGRATION_TEST=1 DEDUP_INTEGRATION_TEST=1 make test-integration
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

pytestmark = pytest.mark.skipif(
    os.environ.get("DEDUP_INTEGRATION_TEST") != "1",
    reason="Set DEDUP_INTEGRATION_TEST=1 to enable.",
)


@pytest.fixture(scope="module")
def session_factory():
    db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+psycopg://jobfitengine:jobfitengine@localhost:5432/jobfitengine",
    )
    eng = create_engine(db_url)

    repo_root = Path(__file__).resolve().parent.parent.parent
    subprocess.run(
        ["alembic", "upgrade", "head"],
        cwd=repo_root / "apps" / "api",
        check=True,
    )

    SessionLocal = sessionmaker(bind=eng, expire_on_commit=False)
    yield SessionLocal
    eng.dispose()


def test_dedup_assigns_cluster_to_every_completed_version(session_factory) -> None:
    from app.models import canonical, cluster as cluster_models
    from jobfitengine_normalization.enums import NormalizationStatus

    repo_root = Path(__file__).resolve().parent.parent.parent
    subprocess.run(
        [sys.executable, "scripts/run_dedup_demo.py"],
        cwd=repo_root,
        check=True,
    )

    with session_factory() as s:
        outstanding = s.execute(
            select(cluster_models.DedupJob).where(
                cluster_models.DedupJob.status.in_(("pending", "in_progress"))
            )
        ).scalars().all()
        assert outstanding == [], (
            f"{len(outstanding)} dedup_jobs rows still pending after demo"
        )

        unclustered = s.execute(
            select(canonical.Job.id)
            .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
            .where(
                canonical.JobVersion.is_current.is_(True),
                canonical.JobVersion.normalization_status == NormalizationStatus.COMPLETED,
                canonical.Job.cluster_id.is_(None),
            )
        ).all()
        assert unclustered == [], (
            f"{len(unclustered)} completed jobs lack cluster_id"
        )

        clusters = s.execute(select(cluster_models.JobCluster)).scalars().all()
        for c in clusters:
            actual = s.execute(
                select(canonical.Job).where(canonical.Job.cluster_id == c.id)
            ).scalars().all()
            assert c.member_count == len(actual), (
                f"cluster {c.id}: member_count={c.member_count}, actual={len(actual)}"
            )
