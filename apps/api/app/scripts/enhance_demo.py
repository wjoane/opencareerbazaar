"""Persisted enhancement demo for the dev compose stack.

Drains every queued ``enhancer_jobs`` row (optionally filtered by portal
slug or capped via ``--limit``) and runs
:func:`enhance_version_callable` for each. The canonical ``JobVersion``
is gap-filled and the downstream ``DedupJob`` outbox is created through
the exact code path the Celery task exercises, so this demo never
re-implements enhancement persistence.

Like :mod:`app.scripts.normalize_demo` it passes ``enqueue_dedup_task=False``:
the synchronous demo chain must not fan out to Celery, so it leaves the
``DedupJob(PENDING)`` row for ``make dedup-demo`` to drain. This closes the
``normalize -> enhance -> dedup`` chain without relying on the background
worker + beat ``drain_stalled_outboxes`` redrive.

Typical container invocation:

    python -m app.scripts.enhance_demo
    python -m app.scripts.enhance_demo --portal lever-palantir
    python -m app.scripts.enhance_demo --limit 5

Exit codes:

* ``0`` on success (``completed`` and ``skipped`` both proceed to dedup)
* ``1`` when at least one selected job ends in ``failed``
* ``2`` when the queue has zero matching pending jobs (the prerequisite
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

from sqlalchemy import select

from app.db import get_session_factory
from app.models import canonical, ingestion as ing
from app.models.ingestion import EnhancerJobStatus
from app.scripts._demo_utils import (
    add_common_args,
    configure_logging,
    scope_label as _scope_label,
)
from app.workers.enhancement_tasks import ENHANCER_VERSION, enhance_version_callable
from jobfitengine_shared.logging import get_logger

log = get_logger("normalization", "general")


def _default_output_root() -> Path:
    container_root = Path("/data")
    if container_root.is_dir():
        return container_root / "processed" / "enhancement"
    return Path("data") / "processed" / "enhancement"


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--config",
        default=None,
        help="Path to portals.yml (default: settings.portals_config_path).",
    )
    p.add_argument(
        "--portal",
        action="append",
        dest="portals",
        help="Restrict to enhancer_jobs whose portal slug matches.",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Process at most N queued jobs.",
    )
    p.add_argument(
        "--retry-failed",
        action="store_true",
        default=False,
        help="Also retry enhancer_jobs that previously failed (e.g. after a transient gateway error).",
    )
    add_common_args(p)
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args)

    selectable = (
        [EnhancerJobStatus.QUEUED, EnhancerJobStatus.FAILED]
        if args.retry_failed
        else [EnhancerJobStatus.QUEUED]
    )

    factory = get_session_factory()
    with factory() as s:
        stmt = (
            select(ing.EnhancerJob.job_version_id, ing.IngestionPortal.portal_id)
            .join(
                canonical.JobVersion,
                canonical.JobVersion.id == ing.EnhancerJob.job_version_id,
            )
            .join(canonical.Job, canonical.Job.id == canonical.JobVersion.job_id)
            .join(
                ing.IngestionPortal,
                ing.IngestionPortal.id == canonical.Job.portal_uid,
            )
            .where(ing.EnhancerJob.status.in_(selectable))
            .order_by(ing.EnhancerJob.enqueued_at)
        )
        if args.portals:
            stmt = stmt.where(ing.IngestionPortal.portal_id.in_(args.portals))
        if args.limit:
            stmt = stmt.limit(args.limit)
        targets = s.execute(stmt).all()

    if not targets:
        log.error(
            "no queued enhancer_jobs match; run `make normalize-demo` first",
            scope=_scope_label(args.portals),
            retry_failed=args.retry_failed,
        )
        return 2

    log.info("found queued enhancer_jobs", count=len(targets))
    portal_histogram: Counter[str] = Counter()
    completed = 0
    skipped = 0
    failed = 0
    processed = 0
    for version_id, portal_slug in targets:
        portal_histogram[portal_slug] += 1
        processed += 1
        try:
            enhance_version_callable(
                job_version_id=str(version_id),
                config_path=args.config,
                enqueue_dedup_task=False,
            )
        except Exception as exc:
            # The callable already marked the row failed inside its own
            # transaction. We swallow here so one bad listing doesn't abort
            # the whole demo; the final status check below categorizes it.
            log.error(
                "enhance_version_callable raised",
                job_version_id=str(version_id),
                exc=exc,
            )
        with factory() as s:
            status = s.scalars(
                select(ing.EnhancerJob.status).where(
                    ing.EnhancerJob.job_version_id == version_id
                )
            ).one()
        if status == EnhancerJobStatus.COMPLETED:
            completed += 1
        elif status == EnhancerJobStatus.SKIPPED:
            skipped += 1
        elif status == EnhancerJobStatus.FAILED:
            failed += 1
            log.error(
                "enhancer_job ended in failed",
                job_version=str(version_id),
                portal=portal_slug,
            )

    out_root = Path(args.out) if args.out else _default_output_root()
    out_root.mkdir(parents=True, exist_ok=True)
    summary = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "enhancer_version": ENHANCER_VERSION,
        "selected_jobs": len(targets),
        "processed": processed,
        "completed": completed,
        "skipped": skipped,
        "failed": failed,
        "portal_histogram": dict(portal_histogram),
    }
    summary_path = out_root / "_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True))
    log.info("summary written", path=str(summary_path))

    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
