"""Celery task for the post-normalization LLM enhancement stage.

Thin wrapper around ``enhance_version_callable``. Mirrors the lifecycle of
``normalize_listing_callable``: the task owns the session and commits the
``in_progress`` bookkeeping before the work. On the completed/skipped paths it
creates (or resets) the downstream ``DedupJob`` and the caller enqueues
``deduplicate_version`` — making the chain ``normalize -> enhance -> dedup``.

Failure policy mirrors the normalize task:
- A permanent LLM/parse failure inside the pipeline (4xx gateway error, blank /
  non-JSON response, uncomposable prompt) is non-fatal: the pipeline swallows
  it, gaps stay NULL, and the version still proceeds to dedup.
- A permanent setup error — a config-load failure (missing portals FILE or a
  malformed ``enhancement`` block) or a vanished target row — marks the row
  failed without re-raising: retrying cannot fix it, so the task does NOT
  autoretry (it would just burn retries). Parallels the
  ``NormalizationConfigError`` handling in the normalize task.
- Any other error (including a *transient* gateway failure re-raised by the
  pipeline) marks the row failed and re-raises for Celery autoretry. If retries
  are exhausted, or the downstream dedup enqueue is lost, the periodic
  ``drain_stalled_outboxes`` beat task re-enqueues the stalled row.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_session_factory
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.workers.celery_app import celery_app
from app.workers.dedup_tasks import deduplicate_version
from jobfitengine_deduplication.enums import DedupJobStatus
from jobfitengine_llm_gateway import LiteLLMCompletionClient
from jobfitengine_normalization import (
    ConfigValidationError,
    EnhancementConfig,
    EnhancementPipeline,
    EnhancementResult,
    load_enhancement_configs,
)
from jobfitengine_shared.logging import get_logger

ENHANCER_VERSION = "0.1.0"


class _TargetMissing(RuntimeError):
    """The job version (or its job/portal) no longer exists.

    A permanent condition: retrying cannot resurrect a deleted row, so it is
    handled like a config error (mark failed, no autoretry) rather than re-raised.
    """


# Permanent setup failures are deterministic: retrying cannot fix a missing file,
# a malformed enhancement block, or a vanished target row, so these are marked
# failed without re-raising (Celery would otherwise burn its retries on the same
# error). Mirrors the ``NormalizationConfigError`` permanent path in normalize.
_PERMANENT_ERRORS = (FileNotFoundError, ConfigValidationError, _TargetMissing)

# Job-version columns the enhancement stage reads for shared prompt content.
_CONTENT_FIELDS = ("title", "description_plain")


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _build_completion_client() -> LiteLLMCompletionClient:
    return LiteLLMCompletionClient(
        base_url=settings.litellm_base_url,
        api_key=settings.litellm_master_key,
        timeout_seconds=settings.llm_completion_timeout_seconds,
    )


def _resolve_targets(
    s: Session, version_uid: uuid.UUID
) -> tuple[canonical.JobVersion, str]:
    """Return the version and its owning portal id in a single join.

    Raises :class:`_TargetMissing` (a permanent error — no autoretry) when the
    version or its job/portal row is gone.
    """
    row = s.execute(
        select(canonical.JobVersion, ing.IngestionPortal.portal_id)
        .join(canonical.Job, canonical.Job.id == canonical.JobVersion.job_id)
        .join(ing.IngestionPortal, ing.IngestionPortal.id == canonical.Job.portal_uid)
        .where(canonical.JobVersion.id == version_uid)
    ).one_or_none()
    if row is None:
        raise _TargetMissing(
            f"job version {version_uid} (or its job/portal) not found for enhancer job"
        )
    version, portal_id = row
    return version, portal_id


def _run_enhancement(
    *, version: canonical.JobVersion, config: EnhancementConfig
) -> EnhancementResult:
    version_fields = {f: getattr(version, f) for f in config.fields}
    content = {f: getattr(version, f) or "" for f in _CONTENT_FIELDS}
    with _build_completion_client() as client:
        pipeline = EnhancementPipeline(
            completion_client=client,
            completion_model=settings.default_chat_model,
        )
        return pipeline.run(
            version_fields=version_fields, content=content, config=config
        )


def _apply_result(
    version: canonical.JobVersion, result: EnhancementResult, enhancer_version: str
) -> None:
    for field, value in result.updated.items():
        setattr(version, field, value)
    if result.meta or result.errors:
        meta = dict(version.extraction_metadata or {})
        meta.update(result.meta)
        meta["_meta"] = {**meta.get("_meta", {}), "enhancer_version": enhancer_version}
        version.extraction_metadata = meta
    if result.errors:
        # ``partial`` is a normalization-completeness signal; an enhancement
        # coercion miss is recorded in ``extraction_errors`` but must not relabel
        # an otherwise-complete version as partial.
        version.extraction_errors = [
            *(version.extraction_errors or []),
            *[e.model_dump() for e in result.errors],
        ]


def _handoff_to_dedup(s: Session, version_id: uuid.UUID) -> None:
    """Create or reset the DedupJob(PENDING) outbox for this version."""
    outbox = s.execute(
        select(cluster_models.DedupJob).where(
            cluster_models.DedupJob.job_version_id == version_id
        )
    ).scalar_one_or_none()
    if outbox is None:
        s.add(
            cluster_models.DedupJob(
                job_version_id=version_id,
                status=DedupJobStatus.PENDING,
                enqueued_at=_utcnow(),
            )
        )
    else:
        outbox.status = DedupJobStatus.PENDING
        outbox.last_error = None
        outbox.processed_at = None
    s.flush()


def _begin_attempt(enh_job: ing.EnhancerJob) -> None:
    enh_job.status = ing.EnhancerJobStatus.IN_PROGRESS
    enh_job.started_at = _utcnow()
    enh_job.attempts = (enh_job.attempts or 0) + 1
    enh_job.last_error = None
    enh_job.completed_at = None


def _mark_failed(enh_job: ing.EnhancerJob, exc: Exception) -> None:
    enh_job.status = ing.EnhancerJobStatus.FAILED
    enh_job.last_error = str(exc)[:1000]
    enh_job.completed_at = _utcnow()


def _process(
    s: Session,
    *,
    enh_job: ing.EnhancerJob,
    version_uid: uuid.UUID,
    config_path: Path,
    enhancer_version: str,
) -> bool:
    """Run enhancement (or skip), hand off to dedup, finalize the row.

    Returns True when the version proceeded to dedup (so the caller should
    enqueue ``deduplicate_version``); returns False on a permanent failure that
    must not autoretry. Re-raises on a transient failure so Celery autoretries.
    """
    task_log = get_logger("normalization", "general")
    try:
        version, portal_id = _resolve_targets(s, version_uid)
        task_log = get_logger("normalization", portal_id)
        config = load_enhancement_configs(config_path).get(portal_id)
        if config is None:
            enh_job.status = ing.EnhancerJobStatus.SKIPPED
        else:
            result = _run_enhancement(version=version, config=config)
            _apply_result(version, result, enhancer_version)
            enh_job.status = ing.EnhancerJobStatus.COMPLETED
            task_log.info(
                "enhancement applied", portal_id=portal_id,
                job_version_id=str(version_uid),
                filled=len(result.updated), errors=len(result.errors),
            )
        _handoff_to_dedup(s, version_uid)
        enh_job.completed_at = _utcnow()
        s.commit()
        return True
    except _PERMANENT_ERRORS as exc:
        s.rollback()
        _mark_failed(enh_job, exc)
        s.commit()
        task_log.error(
            "enhancement permanently failed (no retry)",
            job_version_id=str(version_uid),
            error_type=type(exc).__name__, exc=exc,
        )
        return False
    except Exception as exc:  # noqa: BLE001
        s.rollback()
        _mark_failed(enh_job, exc)
        s.commit()
        task_log.error(
            "enhancement failed", job_version_id=str(version_uid), exc=exc
        )
        raise


def enhance_version_callable(
    *,
    job_version_id: str,
    session_factory: Callable[[], Session] | None = None,
    config_path: str | Path | None = None,
    enhancer_version: str = ENHANCER_VERSION,
    enqueue_dedup_task: bool = True,
) -> None:
    session_factory = session_factory or get_session_factory()
    config_path = Path(config_path or settings.portals_config_path)
    version_uid = uuid.UUID(job_version_id)

    with session_factory() as s:
        enh_job = s.scalars(
            select(ing.EnhancerJob).where(ing.EnhancerJob.job_version_id == version_uid)
        ).one()
        _begin_attempt(enh_job)
        s.commit()
        proceeded = _process(
            s, enh_job=enh_job, version_uid=version_uid,
            config_path=config_path, enhancer_version=enhancer_version,
        )

    if proceeded and enqueue_dedup_task:
        try:
            deduplicate_version.delay(job_version_id)
        except Exception:  # noqa: BLE001
            get_logger("normalization", "general").warn(
                "dedup enqueue failed; PENDING DedupJob will be redriven by "
                "drain_stalled_outboxes",
                job_version_id=job_version_id,
            )


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.enhancement_tasks.enhance_version",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def enhance_version(job_version_id: str) -> None:
    enhance_version_callable(job_version_id=job_version_id)
