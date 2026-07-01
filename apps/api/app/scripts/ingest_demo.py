"""Persisted ingestion demo for the dev compose stack (M7 decoupled flow).

Runs one synchronous incremental ingestion pass per selected portal using
the producer→drain flow: DiscoveryRunService enqueues scrape_jobs, then
ScrapeWorkerService processes each job in-process (no Celery/Redis
required). Raw artifacts are written to the filesystem artifact store and
ingestion state is persisted to Postgres/SQLite.

Always runs in incremental mode — a full sweep now paginates a portal's
board unbounded (no restrictions), which is unsuitable for a demo run.

Typical container invocation:

    python -m app.scripts.ingest_demo
    python -m app.scripts.ingest_demo --portal lever-palantir
    python -m app.scripts.ingest_demo --config config/portals.example.yml

Exit codes:

* ``0`` on success
* ``1`` when no selected portal yielded any successful scrape
* ``2`` on a CLI / configuration error (unknown portal, empty selection)
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from jobfitengine_ingestion import HttpClient, RawArtifactStore, SpoolStore, load_portal_config
from jobfitengine_ingestion.config import PortalConfig
from jobfitengine_ingestion.http import HttpxClient
from jobfitengine_shared.logging import get_logger

from app.core.config import settings
from app.db import get_session_factory
from app.models import ScrapeJob
from app.scripts._demo_utils import add_common_args, configure_logging
from app.services.ingestion.discovery_run import DiscoveryRunService
from app.services.ingestion.factories import build_raw_artifact_store, build_spool_store
from app.services.ingestion.scrape_worker import ScrapeWorkerService

log = get_logger("ingestion", "general")

# Demo runs always use incremental discovery: a full sweep now paginates
# unbounded, which would make a demo run arbitrarily slow/expensive.
MODE = "incremental"


def _default_output_root() -> Path:
    container_root = Path("/data")
    if container_root.is_dir():
        return container_root / "processed" / "ingestion"
    return Path("data") / "processed" / "ingestion"


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--config",
        default=settings.portals_config_path,
        help="Path to portals.yml (default: settings.portals_config_path).",
    )
    p.add_argument(
        "--portal",
        action="append",
        dest="portals",
        help="Restrict to a specific portal id (may be passed multiple times).",
    )
    add_common_args(p)
    return p.parse_args(argv)


def _lease_for_demo(session_factory: sessionmaker[Session], job_id: uuid.UUID, now: datetime) -> None:
    from datetime import timedelta
    with session_factory() as s:
        job = s.get(ScrapeJob, job_id)
        if job and job.status == "queued":
            job.status = "in_progress"
            job.locked_by = "dispatcher"
            job.lease_expires_at = now + timedelta(hours=1)
            s.commit()


def run_demo(
    portal: PortalConfig, *, mode: str, session_factory: sessionmaker[Session],
    http: HttpClient, store: RawArtifactStore, spool: SpoolStore,
    policy_factory: Any = None,
) -> dict[str, Any]:
    """Run the producer→drain flow for one portal in-process."""
    from app.models import IngestionPortal
    discovery = DiscoveryRunService(
        session_factory=session_factory, http=http, spool=spool,
        policy_factory=policy_factory,
    )
    try:
        summary = discovery.run_for_portal(portal, mode=mode)
    except Exception as exc:  # noqa: BLE001
        return {"portal_id": portal.id, "mode": mode, "status": "error",
                "run_id": None, "enqueued": 0, "completed": 0, "failed": 0,
                "error": str(exc)}

    worker = ScrapeWorkerService(
        session_factory=session_factory, http=http, store=store, spool=spool,
        worker_id="demo", policy_factory=policy_factory,
    )
    now = datetime.now(tz=timezone.utc)
    with session_factory() as s:
        portal_row = s.execute(
            select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
        ).scalar_one_or_none()
        job_ids = list(s.scalars(
            select(ScrapeJob.id).where(
                ScrapeJob.portal_uid == portal_row.id,
                ScrapeJob.status == "queued",
            )
        )) if portal_row else []

    completed = failed = 0
    for jid in job_ids:
        _lease_for_demo(session_factory, jid, now)
        worker.run_one(jid, portal)
        with session_factory() as s:
            job = s.get(ScrapeJob, jid)
            if job and job.status == "completed":
                completed += 1
            else:
                failed += 1

    return {"portal_id": portal.id, "mode": mode, "status": "completed",
            "run_id": str(summary.run_id), "enqueued": summary.enqueued,
            "completed": completed, "failed": failed}


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    configure_logging(args)

    doc = load_portal_config(args.config)
    selected = doc.enabled_portals()
    if args.portals:
        wanted = set(args.portals)
        unknown = wanted - {p.id for p in doc.portals}
        if unknown:
            log.error("unknown portal ids", ids=", ".join(sorted(unknown)))
            return 2
        selected = [p for p in selected if p.id in wanted]

    if not selected:
        log.error(
            "no portals selected; check --portal and the 'enabled: true' flags",
            config=str(args.config),
        )
        return 2

    session_factory = get_session_factory()
    http = HttpxClient(timeout_seconds=30.0)
    store = build_raw_artifact_store()
    spool = build_spool_store()

    runs: list[dict[str, Any]] = []
    for portal in selected:
        get_logger("ingestion", portal.id).info("running ingestion", mode=MODE)
        result = run_demo(portal, mode=MODE,
                          session_factory=session_factory, http=http, store=store, spool=spool)
        runs.append(result)
        if result["status"] == "completed":
            get_logger("ingestion", portal.id).info(
                "portal run complete",
                enqueued=result["enqueued"],
                completed=result["completed"],
                failed=result["failed"],
            )
        else:
            get_logger("ingestion", portal.id).error("portal aborted", error=result.get("error"))

    out_root = Path(args.out) if args.out else _default_output_root()
    out_root.mkdir(parents=True, exist_ok=True)
    total_completed = sum(r.get("completed", 0) for r in runs)
    summary_doc = {
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "config_path": str(args.config),
        "mode": MODE,
        "selected_portals": [p.id for p in selected],
        "total_completed": total_completed,
        "runs": runs,
    }
    summary_path = out_root / "_summary.json"
    summary_path.write_text(json.dumps(summary_doc, indent=2, sort_keys=True))
    log.info("summary written", path=str(summary_path))

    if total_completed == 0:
        log.error("every selected portal completed zero listings; treating as failure")
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
