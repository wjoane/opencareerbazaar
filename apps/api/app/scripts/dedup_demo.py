"""Persisted deduplication demo for the dev compose stack.

Drains pending ``dedup_jobs`` rows and clusters every selected
``JobVersion`` through :class:`DeduplicationService`. Preserves the
summary shape of the original ``scripts/run_dedup_demo.py`` host script
(``processed``, ``failed``, cluster size + match-reason histograms) so
operators reading either path see the same numbers.

Typical container invocation:

    python -m app.scripts.dedup_demo
    python -m app.scripts.dedup_demo --portal lever-palantir
    python -m app.scripts.dedup_demo --reset

Exit codes:

* ``0`` on success
* ``1`` when at least one dedup run errored
* ``2`` when the queue has zero matching pending rows (the prerequisite
  ``make normalize-demo`` did not produce work)
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from typing import Any, cast as typing_cast
from sqlalchemy import Table, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session_factory
from app.scripts._demo_utils import add_common_args, configure_logging, scope_label as _scope_label
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.services.deduplication.service import DeduplicationService
from jobfitengine_deduplication.enums import DedupJobStatus
from jobfitengine_shared.logging import get_logger

log = get_logger("deduplication", "general")


def _default_output_root() -> Path:
    container_root = Path("/data")
    if container_root.is_dir():
        return container_root / "processed" / "deduplication"
    return Path("data") / "processed" / "deduplication"


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--portal",
        action="append",
        dest="portals",
        help="Restrict to dedup_jobs whose portal slug matches.",
    )
    p.add_argument(
        "--reset",
        action="store_true",
        help=(
            "Reset every Job.cluster_id to NULL and every DedupJob.status to "
            "pending before running. Useful for re-running against the same DB."
        ),
    )
    add_common_args(p)
    return p.parse_args(argv)


def _reset_state(factory: sessionmaker[Session]) -> None:
    jobs_t = typing_cast(Table, canonical.Job.__table__)
    loc_t = typing_cast(Table, cluster_models.JobClusterLocation.__table__)
    lang_t = typing_cast(Table, cluster_models.JobClusterLanguage.__table__)
    cluster_t = typing_cast(Table, cluster_models.JobCluster.__table__)
    outbox_t = typing_cast(Table, cluster_models.DedupJob.__table__)
    with factory() as s:
        s.execute(jobs_t.update().values(cluster_id=None, cluster_match_reason=None))
        s.execute(loc_t.delete())
        s.execute(lang_t.delete())
        s.execute(cluster_t.delete())
        s.execute(
            outbox_t.update().values(
                status=DedupJobStatus.PENDING,
                attempt_count=0,
                last_error=None,
                processed_at=None,
            )
        )
        s.commit()


def _select_pending(factory: sessionmaker[Session], portals: Sequence[str] | None) -> list[Any]:
    with factory() as s:
        stmt = (
            select(
                cluster_models.DedupJob.job_version_id,
                ing.IngestionPortal.portal_id,
            )
            .join(
                canonical.JobVersion,
                canonical.JobVersion.id == cluster_models.DedupJob.job_version_id,
            )
            .join(canonical.Job, canonical.Job.id == canonical.JobVersion.job_id)
            .join(
                ing.IngestionPortal,
                ing.IngestionPortal.id == canonical.Job.portal_uid,
            )
            .where(cluster_models.DedupJob.status == DedupJobStatus.PENDING)
        )
        if portals:
            stmt = stmt.where(ing.IngestionPortal.portal_id.in_(portals))
        return list(s.execute(stmt).all())


def _build_summary(factory: sessionmaker[Session]) -> dict[str, Any]:
    with factory() as s:
        clusters = s.execute(select(cluster_models.JobCluster)).scalars().all()
        joins = s.execute(
            select(
                canonical.Job.cluster_match_reason,
                ing.IngestionPortal.portal_id,
            )
            .join(
                ing.IngestionPortal,
                ing.IngestionPortal.id == canonical.Job.portal_uid,
            )
            .where(canonical.Job.cluster_id.is_not(None))
        ).all()

    size_buckets: Counter[str] = Counter()
    for c in clusters:
        size = c.member_count
        bucket = (
            "1" if size == 1
            else "2" if size == 2
            else "3-5" if size <= 5
            else "6+"
        )
        size_buckets[bucket] += 1

    reason_by_portal: dict[str, Counter[str]] = {}
    for reason, portal in joins:
        reason_by_portal.setdefault(portal, Counter())[
            reason.value if reason else "null"
        ] += 1

    return {
        "total_clusters": len(clusters),
        "cluster_size_histogram": dict(size_buckets),
        "match_reason_by_portal": {
            p: dict(counter) for p, counter in reason_by_portal.items()
        },
    }


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args)

    factory = get_session_factory()
    if args.reset:
        _reset_state(factory)

    targets = _select_pending(factory, args.portals)
    if not targets:
        log.error(
            "no pending dedup_jobs match; run `make normalize-demo` first (or pass --reset)",
            scope=_scope_label(args.portals),
        )
        return 2

    log.info("found pending dedup_jobs", count=len(targets))
    success = 0
    failed = 0
    for version_id, portal_slug in targets:
        with factory() as s:
            try:
                DeduplicationService(s).deduplicate_version(version_id)
                s.commit()
                success += 1
            except Exception as exc:  # noqa: BLE001 - boundary
                log.error(
                    "dedup failed",
                    portal=portal_slug,
                    version=str(version_id),
                    exc=exc,
                )
                s.rollback()
                failed += 1

    summary = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "processed": success,
        "failed": failed,
        **_build_summary(factory),
    }

    out_root = Path(args.out) if args.out else _default_output_root()
    out_root.mkdir(parents=True, exist_ok=True)
    summary_path = out_root / "_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True))
    log.info("summary written", path=str(summary_path))
    print(json.dumps(summary, indent=2, sort_keys=True))

    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
