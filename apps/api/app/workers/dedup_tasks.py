"""Celery task for the deduplication pipeline.

Thin wrapper around ``deduplicate_version_callable`` so the business
logic can be unit-tested without a broker. Mirrors the lifecycle
pattern in ``normalization_tasks.normalize_listing_callable``.

Transaction contract: ``DeduplicationService`` is flush-only on both
success and failure paths. On the success path the worker commits.  On
the failure path the worker rolls back the whole transaction (discarding
any partial cluster mutations), then uses a fresh session via
``_mark_outbox_failed`` to persist the FAILED outbox state atomically.
"""

from __future__ import annotations

import uuid
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_session_factory
from app.models import canonical as can, cluster as cluster_models, ingestion as ing
from app.services.deduplication.matchers import TieredMatcher
from app.services.deduplication.service import DeduplicationService
from app.workers.celery_app import celery_app
from app.workers.enhancement_tasks import enhance_cluster
from opencareerbazaar_deduplication import DedupJobStatus
from opencareerbazaar_shared.logging import get_logger, portal_log_scope


def _mark_outbox_failed(
    factory: Callable[..., Any],
    version_uid: uuid.UUID,
    error_msg: str,
    portal_id: str = "general",
) -> None:
    try:
        with factory() as s:
            outbox = s.execute(
                select(cluster_models.DedupJob).where(
                    cluster_models.DedupJob.job_version_id == version_uid
                )
            ).scalar_one_or_none()
            if outbox is not None:
                outbox.status = DedupJobStatus.FAILED
                outbox.attempt_count = (outbox.attempt_count or 0) + 1
                outbox.last_error = error_msg
                s.commit()
    except Exception as exc:
        get_logger("deduplication", portal_id).error(
            "failed to record dedup failure in outbox",
            job_version_id=str(version_uid),
            exc=exc,
        )


def deduplicate_version_callable(
    *,
    job_version_id: str,
    session_factory: Callable[[], Session] | None = None,
    enqueue_enhance_task: bool = True,
) -> None:
    factory = session_factory or get_session_factory()
    version_uid = uuid.UUID(job_version_id)

    with factory() as s:
        version = s.get(can.JobVersion, version_uid)
        job = s.get(can.Job, version.job_id) if version is not None else None
        portal = s.get(ing.IngestionPortal, job.portal_uid) if job is not None else None
        portal_id = portal.portal_id if portal is not None else "general"
        task_log = get_logger("deduplication", portal_id)

        try:
            matcher = TieredMatcher.default(
                title_threshold=settings.fuzzy_title_threshold,
                min_length=settings.fuzzy_min_length,
            )
            with portal_log_scope(portal_id):
                cluster_id = DeduplicationService(s, matcher=matcher).deduplicate_version(
                    version_uid
                )
            s.commit()
        except Exception as exc:
            task_log.error("deduplication failed", job_version_id=job_version_id, exc=exc)
            s.rollback()
            _mark_outbox_failed(factory, version_uid, str(exc)[:1000], portal_id=portal_id)
            raise

    if cluster_id is not None and enqueue_enhance_task:
        try:
            enhance_cluster.delay(str(cluster_id))
        except Exception:  # noqa: BLE001
            task_log.warn(
                "enhance enqueue failed; QUEUED EnhancerJob will be redriven "
                "by drain_stalled_outboxes",
                cluster_id=str(cluster_id),
            )


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.dedup_tasks.deduplicate_version",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def deduplicate_version(job_version_id: str) -> None:
    deduplicate_version_callable(job_version_id=job_version_id)
