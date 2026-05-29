"""Celery tasks orchestrating ingestion.

Each task is a thin wrapper around :class:`IngestionService`. Tasks:

* keep no module-level service state — they call
  :func:`build_ingestion_service` on demand so a worker that has been
  alive for hours always picks up fresh settings / clients;
* load the validated portal config from ``settings.portals_config_path``
  every tick — config changes propagate to running workers without
  a redeploy;
* return a small JSON-serialisable summary so Celery's result backend
  carries useful state.

The Celery surface deliberately matches the README:

* :func:`dispatch_due_portal_scans` — scheduler tick.
* :func:`run_portal_full_scan` / :func:`run_portal_incremental_scan` —
  single-portal run with persisted state.
* :func:`rescrape_listing` — refresh one known listing, enqueue
  normalization on content change.

(The README also names ``scrape_listing(scrape_job_id)`` — that hook is
deferred until per-job retry semantics are needed in production; today
the pipeline scrapes every discovered listing inside one task.)
"""

from __future__ import annotations

import logging
import os
import uuid
from typing import Any

from jobfitengine_ingestion import load_portal_config
from jobfitengine_ingestion.config import PortalConfig

from app.core.config import settings
from app.services.ingestion import build_ingestion_service
from app.services.ingestion.service import RunSummary
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

# Set of config paths already logged as missing, keyed by path so a
# config-path change still warns once for the new path. Bounds the
# log volume from the 60s beat tick.
_missing_portals_paths_warned: set[str] = set()


def _find_portal(portal_id: str) -> PortalConfig:
    """Load and validate ``portals.yml`` and return the matching portal."""

    doc = load_portal_config(settings.portals_config_path)
    for portal in doc.portals:
        if portal.id == portal_id:
            return portal
    raise ValueError(f"unknown portal_id {portal_id!r}")


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.dispatch_due_portal_scans",
    bind=False,
)
def dispatch_due_portal_scans() -> dict[str, Any]:
    """Scheduler tick: enqueue full / incremental scans for due portals.

    The compose stack starts a Celery beat that fires this task every
    60 seconds. A fresh ``.env`` copied from the template points
    ``PORTALS_CONFIG_PATH`` at a file operators are expected to author;
    if it's missing we no-op rather than raise, otherwise a default
    ``make dev-up`` would crash-loop the scheduler service.

    The missing-path warning fires once per path; if the path later
    appears and then disappears again, the discard below ensures a
    fresh warning rather than silent skipping.
    """

    config_path = settings.portals_config_path
    if not os.path.exists(config_path):
        if config_path not in _missing_portals_paths_warned:
            logger.warning(
                "dispatch_due_portal_scans: portals config not found, skipping",
                extra={"portals_config_path": config_path},
            )
            _missing_portals_paths_warned.add(config_path)
        return {"due": 0, "dispatched": [], "reason": "config_missing"}
    _missing_portals_paths_warned.discard(config_path)
    doc = load_portal_config(settings.portals_config_path)
    service = build_ingestion_service()
    due = service.find_due_portal_ids(doc.enabled_portals())
    dispatched: list[dict[str, str]] = []
    for portal_id, mode in due:
        if mode == "full":
            task = run_portal_full_scan
        else:
            task = run_portal_incremental_scan
        async_result = task.delay(portal_id)
        dispatched.append(
            {"portal_id": portal_id, "mode": mode, "task_id": async_result.id}
        )
    logger.info(
        "dispatch_due_portal_scans",
        extra={"due_count": len(due), "dispatched": dispatched},
    )
    return {"due": len(due), "dispatched": dispatched}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.run_portal_full_scan",
    bind=False,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def run_portal_full_scan(portal_id: str) -> dict[str, Any]:
    """Discover all active listings + scrape each + persist."""

    portal = _find_portal(portal_id)
    service = build_ingestion_service()
    summary = service.run_full_for_portal(portal)
    return _summary_to_dict(summary)


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.run_portal_incremental_scan",
    bind=False,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def run_portal_incremental_scan(portal_id: str) -> dict[str, Any]:
    """Discover newest listings + scrape new ones + persist."""

    portal = _find_portal(portal_id)
    service = build_ingestion_service()
    summary = service.run_incremental_for_portal(portal)
    return _summary_to_dict(summary)


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.rescrape_listing",
    bind=False,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def rescrape_listing(listing_ref_id: str, portal_id: str) -> dict[str, Any]:
    """Refresh one known listing; enqueue normalization on hash change."""

    portal = _find_portal(portal_id)
    service = build_ingestion_service()
    snapshot = service.rescrape_listing(uuid.UUID(listing_ref_id), portal)
    if snapshot is None:
        return {"listing_ref_id": listing_ref_id, "changed": False}
    return {
        "listing_ref_id": listing_ref_id,
        "changed": True,
        "snapshot_id": str(snapshot.id),
        "content_hash": snapshot.content_hash,
        "storage_key": snapshot.storage_key,
    }


def _summary_to_dict(summary: RunSummary) -> dict[str, Any]:
    return {
        "run_id": str(summary.run_id),
        "portal_id": summary.portal_id,
        "mode": summary.mode,
        "status": summary.status,
        "discovered": summary.discovered,
        "scraped": summary.scraped,
        "partial": summary.partial,
        "failed": summary.failed,
    }
