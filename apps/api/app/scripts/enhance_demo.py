"""Persisted enhancement demo for the dev compose stack (M21).

Drains every queued cluster-keyed ``enhancer_jobs`` row (optionally capped
via ``--limit``) and runs :func:`enhance_cluster_callable` for each. The
merged ``JobCluster`` is gap-filled through the exact code path the Celery
task exercises, so this demo never re-implements enhancement persistence.

Enhancement is the terminal stage since M21, so the demo chain is
``make ingest-demo -> make normalize-demo -> make dedup-demo -> make
enhance-demo``. Clusters span portals, so there is no ``--portal`` filter.

Typical container invocation:

    python -m app.scripts.enhance_demo
    python -m app.scripts.enhance_demo --limit 5

Exit codes:

* ``0`` on success (``completed`` and ``skipped`` both count)
* ``1`` when at least one selected job ends in ``failed``, also after the one
  retry that bridges a short provider outage
* ``2`` when the queue has zero matching pending jobs (the prerequisite
  ``make dedup-demo`` did not produce work)
"""

from __future__ import annotations

import argparse
import sys
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session_factory
from app.models import enhancement as enh_models
from app.models.enhancement import EnhancerJobStatus
from app.scripts._demo_utils import add_common_args, configure_logging, write_summary
from app.workers.enhancement_tasks import ENHANCER_VERSION, enhance_cluster_callable
from opencareerbazaar_shared.logging import get_logger

log = get_logger("enhancement", "general")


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
    p.add_argument("--limit", type=int, default=None, help="Process at most N queued jobs.")
    p.add_argument(
        "--retry-failed",
        action="store_true",
        default=False,
        help=(
            "Also retry enhancer_jobs that previously failed "
            "(e.g. after a transient gateway error)."
        ),
    )
    add_common_args(p)
    return p.parse_args(argv)


def _enhance(
    factory: sessionmaker[Session], cluster_id: uuid.UUID, config_path: str | None
) -> str:
    """Run one job and return the status it ended in.

    The callable marks its row failed before raising, so an exception is only
    logged: one bad cluster must not abort the whole demo.
    """
    try:
        enhance_cluster_callable(cluster_id=str(cluster_id), config_path=config_path)
    except Exception as exc:  # noqa: BLE001 - boundary
        log.error("enhance_cluster_callable raised", cluster_id=str(cluster_id), exc=exc)
    with factory() as s:
        return s.scalars(
            select(enh_models.EnhancerJob.status).where(
                enh_models.EnhancerJob.cluster_id == cluster_id
            )
        ).one()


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
            select(enh_models.EnhancerJob.cluster_id)
            .where(enh_models.EnhancerJob.status.in_(selectable))
            .order_by(enh_models.EnhancerJob.enqueued_at)
        )
        if args.limit:
            stmt = stmt.limit(args.limit)
        targets = list(s.scalars(stmt))

    if not targets:
        log.error(
            "no queued enhancer_jobs match; run `make dedup-demo` first",
            retry_failed=args.retry_failed,
        )
        return 2

    log.info("found queued enhancer_jobs", count=len(targets))
    statuses = {
        cluster_id: _enhance(factory, cluster_id, args.config) for cluster_id in targets
    }
    for cluster_id, status in statuses.items():
        if status == EnhancerJobStatus.FAILED:
            log.info("retrying failed enhancer_job", cluster_id=str(cluster_id))
            statuses[cluster_id] = _enhance(factory, cluster_id, args.config)
    counts = Counter(statuses.values())
    failed = counts[EnhancerJobStatus.FAILED]

    out_root = Path(args.out) if args.out else _default_output_root()
    summary = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "enhancer_version": ENHANCER_VERSION,
        "selected_jobs": len(targets),
        "processed": len(statuses),
        "completed": counts[EnhancerJobStatus.COMPLETED],
        "skipped": counts[EnhancerJobStatus.SKIPPED],
        "failed": failed,
    }
    write_summary(out_root, summary, log)

    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
