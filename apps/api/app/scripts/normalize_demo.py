"""Persisted normalization demo for the dev compose stack.

Drains every queued ``normalizer_jobs`` row (optionally filtered by
portal slug or capped via ``--limit``) and runs
:func:`normalize_listing_callable` for each. Canonical job rows plus
the ``dedup_jobs`` outbox are persisted through the exact code path
the Celery task exercises, so this demo never re-implements
normalization persistence.

Typical container invocation:

    python -m app.scripts.normalize_demo
    python -m app.scripts.normalize_demo --portal lever-palantir
    python -m app.scripts.normalize_demo --limit 5

Exit codes:

* ``0`` on success
* ``1`` when at least one selected job ends in ``failed``
* ``2`` when the queue has zero matching pending jobs (the
  prerequisite ``make ingest-demo`` did not produce work)
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from sqlalchemy import select
from app.scripts._demo_utils import add_common_args, configure_logging, scope_label as _scope_label

from app.db import get_session_factory
from app.models import ingestion as ing
from app.workers.normalization_tasks import (
    NORMALIZER_VERSION,
    normalize_listing_callable,
)

log = logging.getLogger(__name__)


def _default_output_root() -> Path:
    container_root = Path("/data")
    if container_root.is_dir():
        return container_root / "processed" / "normalization"
    return Path("data") / "processed" / "normalization"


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
        help="Restrict to NormalizerJobs whose portal slug matches.",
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
        help="Also retry normalizer_jobs that previously failed (e.g. after fixing configs).",
    )
    add_common_args(p)
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args)

    factory = get_session_factory()
    with factory() as s:
        stmt = (
            select(ing.NormalizerJob.id, ing.IngestionPortal.portal_id)
            .join(
                ing.IngestionPortal,
                ing.IngestionPortal.id == ing.NormalizerJob.portal_uid,
            )
            .where(
                ing.NormalizerJob.status.in_(["queued", "failed"])
                if args.retry_failed
                else ing.NormalizerJob.status == "queued"
            )
            .order_by(ing.NormalizerJob.created_at)
        )
        if args.portals:
            stmt = stmt.where(ing.IngestionPortal.portal_id.in_(args.portals))
        if args.limit:
            stmt = stmt.limit(args.limit)
        targets = s.execute(stmt).all()

    if not targets:
        retry_hint = " (or --retry-failed to retry previously failed jobs)" if not args.retry_failed else ""
        log.error(
            "No queued normalizer_jobs match %s. "
            "Run `make ingest-demo` first%s.",
            _scope_label(args.portals),
            retry_hint,
        )
        return 2

    log.info("Found %d queued normalizer_jobs.", len(targets))
    portal_histogram: Counter[str] = Counter()
    completed = 0
    failed = 0
    processed = 0
    for job_id, portal_slug in targets:
        portal_histogram[portal_slug] += 1
        processed += 1
        try:
            normalize_listing_callable(
                normalizer_job_id=str(job_id),
                config_path=args.config,
                enqueue_dedup_task=False,
            )
        except Exception:
            # The callable already marked the row failed inside its own
            # transaction. We swallow here so one bad listing doesn't
            # abort the whole demo; the final status check below
            # categorizes the outcome.
            log.exception(
                "normalize_listing_callable raised",
                extra={"normalizer_job_id": str(job_id)},
            )
        with factory() as s:
            status = s.scalars(
                select(ing.NormalizerJob.status).where(
                    ing.NormalizerJob.id == job_id
                )
            ).one()
        if status == "completed":
            completed += 1
        elif status == "failed":
            failed += 1
            log.error(
                "normalizer_job=%s portal=%s ended in failed",
                str(job_id),
                portal_slug,
            )

    out_root = Path(args.out) if args.out else _default_output_root()
    out_root.mkdir(parents=True, exist_ok=True)
    summary = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "normalizer_version": NORMALIZER_VERSION,
        "selected_jobs": len(targets),
        "processed": processed,
        "completed": completed,
        "failed": failed,
        "portal_histogram": dict(portal_histogram),
    }
    summary_path = out_root / "_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True))
    log.info("summary at %s", summary_path)

    return 1 if failed else 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
