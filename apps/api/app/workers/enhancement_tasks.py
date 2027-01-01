"""Celery task for the post-deduplication LLM enhancement stage (M21).

Thin wrapper around ``enhance_cluster_callable``. The terminal pipeline
stage: the deduplication service creates (or re-queues) one cluster-keyed
``EnhancerJob`` whenever it (re)merges a cluster snapshot, and this task
gap-fills the merged cluster's empty whitelisted fields with a single LLM
call. There is no downstream handoff — the outbox chain is
``normalizer_jobs -> dedup_jobs -> enhancer_jobs``.

Failure policy mirrors the normalize task:
- A permanent LLM/parse failure inside the pipeline (4xx gateway error, blank /
  non-JSON response, uncomposable prompt) is non-fatal: the pipeline swallows
  it and the cluster keeps its gaps NULL.
- A permanent setup error — a config-load failure (missing portals FILE or a
  malformed ``enhancement`` block) or a vanished cluster row — marks the row
  failed without re-raising: retrying cannot fix it, so the task does NOT
  autoretry (it would just burn retries).
- Any other error (including a *transient* gateway failure re-raised by the
  pipeline) marks the row failed and re-raises for Celery autoretry. If retries
  are exhausted the periodic ``drain_stalled_outboxes`` beat task re-enqueues
  the stalled row.

Re-runs are cheap: the pipeline short-circuits without an LLM call when no
whitelisted field is empty, so re-enqueueing on every snapshot re-merge does
not multiply LLM spend.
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
from app.models import cluster as cluster_models, enhancement as enh_models
from app.models.canonical import Job
from app.workers.celery_app import celery_app
from opencareerbazaar_enhancement import (
    RANGE_FIELDS,
    EnhancementConfig,
    EnhancementPipeline,
    EnhancementResult,
    load_enhancement_config,
)
from opencareerbazaar_llm_gateway import LiteLLMCompletionClient
from opencareerbazaar_normalization import ConfigValidationError, NormalizedLanguage
from opencareerbazaar_shared.logging import get_logger

ENHANCER_VERSION = "0.2.0"

log = get_logger("enhancement", "general")


class _TargetMissing(RuntimeError):
    """The job cluster no longer exists.

    A permanent condition: retrying cannot resurrect a deleted row, so it is
    handled like a config error (mark failed, no autoretry) rather than re-raised.
    """


# Permanent setup failures are deterministic: retrying cannot fix a missing file,
# a malformed enhancement block, or a vanished cluster row, so these are marked
# failed without re-raising (Celery would otherwise burn its retries on the same
# error). Mirrors the ``NormalizationConfigError`` permanent path in normalize.
_PERMANENT_ERRORS = (FileNotFoundError, ConfigValidationError, _TargetMissing)

# Cluster columns the enhancement stage reads for shared prompt content.
_CONTENT_FIELDS = ("title", "description_plain")


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _build_completion_client() -> LiteLLMCompletionClient:
    return LiteLLMCompletionClient(
        base_url=settings.litellm_base_url,
        api_key=settings.litellm_master_key,
        timeout_seconds=settings.llm_completion_timeout_seconds,
    )


def _resolve_cluster(s: Session, cluster_uid: uuid.UUID) -> cluster_models.JobCluster:
    cluster = s.get(cluster_models.JobCluster, cluster_uid)
    if cluster is None:
        raise _TargetMissing(f"job cluster {cluster_uid} not found for enhancer job")
    return cluster


def _get_cluster_portal_id(s: Session, cluster_uid: uuid.UUID) -> str:
    """Get the portal ID for a cluster by querying its member jobs."""
    job = s.scalars(
        select(Job)
        .where(Job.cluster_id == cluster_uid)
        .limit(1)
    ).first()
    if job is None:
        raise _TargetMissing(f"no member jobs found for cluster {cluster_uid}")

    # Get the portal's string ID from the ingestion portal record
    portal = job.portal
    return portal.portal_id


def _run_enhancement(
    *, cluster: cluster_models.JobCluster, config: EnhancementConfig
) -> EnhancementResult:
    cluster_fields = {f: getattr(cluster, f) for f in {*config.fields, *RANGE_FIELDS}}
    content = {f: getattr(cluster, f) or "" for f in _CONTENT_FIELDS}
    with _build_completion_client() as client:
        pipeline = EnhancementPipeline(
            completion_client=client,
            completion_model=settings.default_chat_model,
        )
        return pipeline.run(
            cluster_fields=cluster_fields, content=content, config=config
        )


def _to_language_rows(
    languages: list[NormalizedLanguage],
) -> list[cluster_models.JobClusterLanguage]:
    return [
        cluster_models.JobClusterLanguage(
            language_iso639_1=lang.language_iso639_1,
            level=lang.level,
            requirement=lang.requirement,
            raw_text=lang.raw_text,
        )
        for lang in languages
    ]


def _apply_result(
    cluster: cluster_models.JobCluster, result: EnhancementResult, enhancer_version: str
) -> None:
    for field, value in result.updated.items():
        setattr(cluster, field, _to_language_rows(value) if field == "languages" else value)
    if result.meta or result.errors:
        meta = dict(cluster.enhancement_metadata or {})
        meta.update(result.meta)
        # Errors are replaced, not appended: only the latest run's failures
        # describe the current cluster state.
        meta["_errors"] = [e.model_dump() for e in result.errors]
        cluster.enhancement_metadata = meta
    cluster.enhanced_at = _utcnow()
    cluster.enhancer_version = enhancer_version


def _begin_attempt(enh_job: enh_models.EnhancerJob) -> None:
    enh_job.status = enh_models.EnhancerJobStatus.IN_PROGRESS
    enh_job.started_at = _utcnow()
    enh_job.attempts = (enh_job.attempts or 0) + 1
    enh_job.last_error = None
    enh_job.completed_at = None


def _mark_failed(enh_job: enh_models.EnhancerJob, exc: Exception) -> None:
    enh_job.status = enh_models.EnhancerJobStatus.FAILED
    enh_job.last_error = str(exc)[:1000]
    enh_job.completed_at = _utcnow()


def _process(
    s: Session,
    *,
    enh_job: enh_models.EnhancerJob,
    cluster_uid: uuid.UUID,
    config_path: Path,
    enhancer_version: str,
) -> None:
    """Run enhancement (or skip) on the cluster and finalize the outbox row.

    Logs always stay under the ``enhancement`` / ``general`` component-domain
    pair: a cluster can merge listings from several portals, so no single
    portal is "in scope" for it the way one is for ingestion, normalization,
    or deduplication. ``portal_id`` is looked up only to select the
    portal-specific enhancement config block, not to scope the logger.
    """
    try:
        cluster = _resolve_cluster(s, cluster_uid)
        portal_id = _get_cluster_portal_id(s, cluster_uid)
        config = load_enhancement_config(config_path, portal_id)
        if config is None:
            enh_job.status = enh_models.EnhancerJobStatus.SKIPPED
        else:
            result = _run_enhancement(cluster=cluster, config=config)
            _apply_result(cluster, result, enhancer_version)
            enh_job.status = enh_models.EnhancerJobStatus.COMPLETED
            log.info(
                "enhancement applied",
                cluster_id=str(cluster_uid), portal_id=portal_id,
                filled=len(result.updated), errors=len(result.errors),
            )
        enh_job.completed_at = _utcnow()
        s.commit()
    except _PERMANENT_ERRORS as exc:
        s.rollback()
        _mark_failed(enh_job, exc)
        s.commit()
        log.error(
            "enhancement permanently failed (no retry)",
            cluster_id=str(cluster_uid),
            error_type=type(exc).__name__, exc=exc,
        )
    except Exception as exc:  # noqa: BLE001
        s.rollback()
        _mark_failed(enh_job, exc)
        s.commit()
        log.error("enhancement failed", cluster_id=str(cluster_uid), exc=exc)
        raise


def enhance_cluster_callable(
    *,
    cluster_id: str,
    session_factory: Callable[[], Session] | None = None,
    config_path: str | Path | None = None,
    enhancer_version: str = ENHANCER_VERSION,
) -> None:
    session_factory = session_factory or get_session_factory()
    config_path = Path(config_path or settings.portals_config_path)
    cluster_uid = uuid.UUID(cluster_id)

    with session_factory() as s:
        enh_job = s.scalars(
            select(enh_models.EnhancerJob).where(
                enh_models.EnhancerJob.cluster_id == cluster_uid
            )
        ).one()
        _begin_attempt(enh_job)
        s.commit()
        _process(
            s, enh_job=enh_job, cluster_uid=cluster_uid,
            config_path=config_path, enhancer_version=enhancer_version,
        )


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.enhancement_tasks.enhance_cluster",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def enhance_cluster(cluster_id: str) -> None:
    enhance_cluster_callable(cluster_id=cluster_id)
