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

import logging
import uuid
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_session_factory
from app.models import cluster as cluster_models
from app.services.deduplication.service import DeduplicationService
from app.workers.celery_app import celery_app
from jobfitengine_deduplication.enums import DedupJobStatus

log = logging.getLogger(__name__)


def _mark_outbox_failed(factory: Callable[..., Any], version_uid: uuid.UUID, error_msg: str) -> None:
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
    except Exception:
        log.exception(
            "failed to record dedup failure in outbox",
            extra={"job_version_id": str(version_uid)},
        )


def deduplicate_version_callable(
    *,
    job_version_id: str,
    session_factory: Callable[[], Session] | None = None,
) -> None:
    factory = session_factory or get_session_factory()
    version_uid = uuid.UUID(job_version_id)

    with factory() as s:
        try:
            DeduplicationService(s).deduplicate_version(version_uid)
            s.commit()
        except Exception as exc:
            log.exception(
                "deduplication failed",
                extra={"job_version_id": job_version_id},
            )
            s.rollback()
            _mark_outbox_failed(factory, version_uid, str(exc)[:1000])
            raise


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.dedup_tasks.deduplicate_version",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def deduplicate_version(job_version_id: str) -> None:
    deduplicate_version_callable(job_version_id=job_version_id)
