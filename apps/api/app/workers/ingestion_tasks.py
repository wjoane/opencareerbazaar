"""Celery tasks orchestrating ingestion (M7 decoupled architecture).

Task surface:

* :func:`dispatch_due_full_scans` — scheduler tick: enqueues full discovery
  tasks for portals whose last full run is older than
  ``DISCOVERY_FULL_INTERVAL_MINUTES``.
* :func:`dispatch_due_incremental_scans` — scheduler tick: enqueues incremental
  discovery tasks for portals whose last incremental run is older than
  ``DISCOVERY_INCREMENTAL_INTERVAL_MINUTES``.
* :func:`run_portal_full_discovery` / :func:`run_portal_incremental_discovery`
  — discovery producer: paginates one portal, upserts refs, enqueues scrape jobs.
* :func:`dispatch_due_scrape_jobs` — beat-driven dispatcher: leases eligible
  scrape_jobs and routes each to :func:`scrape_listing`.
* :func:`scrape_listing` — consumer: processes one leased scrape_jobs row.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

from opencareerbazaar_ingestion import load_portal_config, PortalConfig
from opencareerbazaar_shared.logging import get_logger

from app.core.config import settings
from app.services.ingestion import (
    build_discovery_service,
    build_dispatch_service,
    build_scheduler_service,
    build_scrape_worker,
)
from app.workers.celery_app import celery_app, full_scan_check_minutes
from app.workers.normalization_tasks import normalize_listing

logger = get_logger("ingestion", "general")

_missing_portals_paths_warned: set[str] = set()


def _load_enabled_portals() -> list[PortalConfig] | None:
    """Load enabled portals from config; log a deduplicated warning when the file is missing."""
    config_path = settings.portals_config_path
    if not os.path.exists(config_path):
        if config_path not in _missing_portals_paths_warned:
            logger.warn(
                "portals config not found, skipping discovery dispatch",
                portals_config_path=config_path,
            )
            _missing_portals_paths_warned.add(config_path)
        return None
    _missing_portals_paths_warned.discard(config_path)
    return load_portal_config(config_path).enabled_portals()


def _find_portal(portal_id: str) -> PortalConfig:
    doc = load_portal_config(settings.portals_config_path)
    for portal in doc.portals:
        if portal.id == portal_id:
            return portal
    raise ValueError(f"unknown portal_id {portal_id!r}")


def _portal_id_for_job(scrape_job_id: str) -> str | None:
    from app.db import get_session_factory
    from app.models import IngestionPortal, ScrapeJob

    sf = get_session_factory()
    with sf() as session:
        job = session.get(ScrapeJob, uuid.UUID(scrape_job_id))
        if job is None:
            return None
        portal = session.get(IngestionPortal, job.portal_uid)
        return portal.portal_id if portal else None


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.dispatch_due_full_scans",
    bind=False,
)
def dispatch_due_full_scans() -> dict[str, Any]:
    """Scheduler tick: enqueue full discovery tasks for portals that are due.

    A scan that has not started by the next tick expires, because that tick finds
    the portal still due and enqueues it again.
    """
    portals = _load_enabled_portals()
    if portals is None:
        return {"due": 0, "dispatched": [], "reason": "config_missing"}
    due_ids = build_scheduler_service().find_due_portal_ids(portals, "full")
    dispatched = [
        {
            "portal_id": pid,
            "task_id": run_portal_full_discovery.apply_async(
                args=(pid,), expires=full_scan_check_minutes * 60
            ).id,
        }
        for pid in due_ids
    ]
    logger.info("dispatch_due_full_scans", due=len(due_ids), dispatched=len(dispatched))
    return {"due": len(due_ids), "dispatched": dispatched}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.dispatch_due_incremental_scans",
    bind=False,
)
def dispatch_due_incremental_scans() -> dict[str, Any]:
    """Scheduler tick: enqueue incremental discovery tasks for portals that are due.

    Unstarted scans expire by the next tick, as in :func:`dispatch_due_full_scans`.
    """
    portals = _load_enabled_portals()
    if portals is None:
        return {"due": 0, "dispatched": [], "reason": "config_missing"}
    due_ids = build_scheduler_service().find_due_portal_ids(portals, "incremental")
    dispatched = [
        {
            "portal_id": pid,
            "task_id": run_portal_incremental_discovery.apply_async(
                args=(pid,), expires=settings.discovery_incremental_interval_minutes * 60
            ).id,
        }
        for pid in due_ids
    ]
    logger.info("dispatch_due_incremental_scans", due=len(due_ids), dispatched=len(dispatched))
    return {"due": len(due_ids), "dispatched": dispatched}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.run_portal_full_discovery",
    bind=False,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def run_portal_full_discovery(portal_id: str) -> dict[str, Any]:
    """Discovery producer: paginate portal, upsert refs, enqueue scrape jobs (full mode)."""
    portal = _find_portal(portal_id)
    summary = build_discovery_service().run_for_portal(portal, mode="full")
    get_logger("ingestion", portal_id).info(
        "discovery complete",
        portal_id=portal_id,
        run_id=str(summary.run_id),
        discovered=summary.discovered,
        enqueued=summary.enqueued,
    )
    return {
        "run_id": str(summary.run_id),
        "portal_id": portal_id,
        "discovered": summary.discovered,
        "enqueued": summary.enqueued,
    }


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.run_portal_incremental_discovery",
    bind=False,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def run_portal_incremental_discovery(portal_id: str) -> dict[str, Any]:
    """Discovery producer: paginate portal, upsert refs, enqueue scrape jobs (incremental)."""
    portal = _find_portal(portal_id)
    summary = build_discovery_service().run_for_portal(portal, mode="incremental")
    get_logger("ingestion", portal_id).info(
        "discovery complete",
        portal_id=portal_id,
        run_id=str(summary.run_id),
        discovered=summary.discovered,
        enqueued=summary.enqueued,
    )
    return {
        "run_id": str(summary.run_id),
        "portal_id": portal_id,
        "discovered": summary.discovered,
        "enqueued": summary.enqueued,
    }


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.scrape_listing",
    bind=False,
)
def scrape_listing(scrape_job_id: str) -> dict[str, Any]:
    """Consumer: process one leased scrape_jobs row."""
    worker = build_scrape_worker(enqueue_normalization=normalize_listing.delay)
    portal_id = _portal_id_for_job(scrape_job_id)
    if portal_id is None:
        logger.warn("job skipped (portal not found)", scrape_job_id=scrape_job_id)
        return {"scrape_job_id": scrape_job_id, "skipped": True}
    portal = _find_portal(portal_id)
    worker.run_one(uuid.UUID(scrape_job_id), portal)
    dispatcher = build_dispatch_service(send=_send_scrape)
    dispatch_next_scrape_job.apply_async(
        args=(portal_id,), countdown=dispatcher.seconds_until_next_release(portal)
    )
    return {"scrape_job_id": scrape_job_id}


def _send_scrape(scrape_job_id: uuid.UUID) -> None:
    scrape_listing.delay(str(scrape_job_id))


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.dispatch_next_scrape_job",
    bind=False,
)
def dispatch_next_scrape_job(portal_id: str) -> dict[str, Any]:
    """Follow a finished scrape with the portal's next one.

    Sent once the portal's cooldown has passed, so a queue drains at the
    configured rate instead of one job per beat tick. The tick only has to start
    idle portals.
    """
    dispatched = build_dispatch_service(send=_send_scrape).dispatch_portal(_find_portal(portal_id))
    return {"dispatched": dispatched}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.dispatch_due_scrape_jobs",
    bind=False,
)
def dispatch_due_scrape_jobs() -> dict[str, Any]:
    """Beat-driven dispatcher: lease eligible scrape_jobs and route to scrape_listing."""
    if not os.path.exists(settings.portals_config_path):
        return {"dispatched": 0, "reason": "config_missing"}
    doc = load_portal_config(settings.portals_config_path)
    svc = build_dispatch_service(send=_send_scrape)
    count = svc.dispatch(doc.enabled_portals())
    return {"dispatched": count}
