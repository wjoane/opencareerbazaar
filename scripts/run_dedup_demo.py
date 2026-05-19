#!/usr/bin/env python3
"""Host-Python deduplication demo.

Drives DeduplicationService over every pending dedup_jobs row, then
prints per-portal cluster-size + per-tier match-reason histograms.

Prerequisites:
  make ingest-demo
  make normalize-demo

Usage:
  python scripts/run_dedup_demo.py
  python scripts/run_dedup_demo.py --portal lever-palantir
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
_APPS_API = _REPO_ROOT / "apps" / "api"
sys.path.insert(0, str(_APPS_API))

from sqlalchemy import select  # noqa: E402

from app.db.session import get_session_factory  # noqa: E402
from app.models import canonical, cluster as cluster_models, ingestion as ing  # noqa: E402
from app.services.deduplication.service import DeduplicationService  # noqa: E402
from jobfitengine_deduplication.enums import DedupJobStatus  # noqa: E402

_OUT_ROOT = _REPO_ROOT / "data" / "processed" / "deduplication"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("--portal", help="Restrict to one portal slug.")
    p.add_argument(
        "--reset", action="store_true",
        help="Reset every Job.cluster_id to NULL and DedupJob.status to pending "
             "before running. Useful for re-running against the same DB.",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    factory = get_session_factory()

    with factory() as s:
        if args.reset:
            s.execute(
                canonical.Job.__table__.update()
                .values(cluster_id=None, cluster_match_reason=None)
            )
            s.execute(cluster_models.JobClusterLocation.__table__.delete())
            s.execute(cluster_models.JobClusterLanguage.__table__.delete())
            s.execute(cluster_models.JobCluster.__table__.delete())
            s.execute(
                cluster_models.DedupJob.__table__.update().values(
                    status=DedupJobStatus.PENDING, attempt_count=0,
                    last_error=None, processed_at=None,
                )
            )
            s.commit()

        stmt = (
            select(cluster_models.DedupJob.job_version_id, ing.IngestionPortal.portal_id)
            .join(
                canonical.JobVersion,
                canonical.JobVersion.id == cluster_models.DedupJob.job_version_id,
            )
            .join(canonical.Job, canonical.Job.id == canonical.JobVersion.job_id)
            .join(ing.IngestionPortal, ing.IngestionPortal.id == canonical.Job.portal_uid)
            .where(cluster_models.DedupJob.status == DedupJobStatus.PENDING)
        )
        if args.portal:
            stmt = stmt.where(ing.IngestionPortal.portal_id == args.portal)
        targets = s.execute(stmt).all()

    print(f"Found {len(targets)} pending dedup_jobs rows.")

    success = 0
    failed = 0
    for version_id, portal_slug in targets:
        with factory() as s:
            try:
                DeduplicationService(s).deduplicate_version(version_id)
                s.commit()
                success += 1
            except Exception as exc:  # noqa: BLE001
                print(f"  {portal_slug}/{version_id}: FAILED — {exc}")
                s.rollback()
                failed += 1

    with factory() as s:
        clusters = s.execute(select(cluster_models.JobCluster)).scalars().all()
        joins = s.execute(
            select(canonical.Job.cluster_match_reason, ing.IngestionPortal.portal_id)
            .join(ing.IngestionPortal, ing.IngestionPortal.id == canonical.Job.portal_uid)
            .where(canonical.Job.cluster_id.is_not(None))
        ).all()

        size_buckets: Counter[str] = Counter()
        for c in clusters:
            size = c.member_count
            bucket = "1" if size == 1 else "2" if size == 2 else "3-5" if size <= 5 else "6+"
            size_buckets[bucket] += 1

        reason_by_portal: dict[str, Counter[str]] = {}
        for reason, portal in joins:
            reason_by_portal.setdefault(portal, Counter())[
                reason.value if reason else "null"
            ] += 1

        summary = {
            "processed": success,
            "failed": failed,
            "total_clusters": len(clusters),
            "cluster_size_histogram": dict(size_buckets),
            "match_reason_by_portal": {
                p: dict(counter) for p, counter in reason_by_portal.items()
            },
        }

    _OUT_ROOT.mkdir(parents=True, exist_ok=True)
    out_path = _OUT_ROOT / "_summary.json"
    out_path.write_text(json.dumps(summary, indent=2, sort_keys=True))
    print(json.dumps(summary, indent=2, sort_keys=True))
    print(f"\nSummary written to {out_path.relative_to(_REPO_ROOT)}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
