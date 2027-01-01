"""Celery task for the normalization pipeline.

The task is a thin wrapper around ``normalize_listing_callable`` so the
business logic can be unit-tested without a broker.

Transactional boundary lives here, not inside
:class:`NormalizationService`. The task owns the session: it commits
once on the success path, and rolls back before recording the failure
on the error path so the failure update doesn't itself crash with
``PendingRollbackError``.

The processing path — portals-config load, artifact load, pipeline
run, service persist — runs inside a single failure handler so that
any pre-persist exception (unreadable config file, missing portal
key, artifact-store miss, pipeline validation error) lands the
``NormalizerJob`` in the same ``failed`` audit state as a persistence
error. Lifecycle bookkeeping (``in_progress``/``attempts``) is
committed *before* the work, and ``last_error`` / ``completed_at``
are cleared on attempt start so a successful retry doesn't carry over
the previous failure's audit fields.

Raw artifacts are loaded through the shared
:class:`RawArtifactStore` abstraction so the worker speaks to the same
bucket / prefix the ingestion service wrote to. This subsumes the
older filesystem-traversal concern because both
:class:`FilesystemArtifactStore` and :class:`S3ArtifactStore` enforce
storage-key containment themselves.
"""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_session_factory
from app.models import Company, JobVersion, ingestion as ing
from app.services.normalization import NormalizationService, build_raw_artifact_store
from app.services.normalization.ats_detection import (
    AtsDetectionResult,
    AtsDetectionService,
)
from app.services.normalization.company_resolver import CompanyResolver
from app.workers.celery_app import celery_app
from app.workers.dedup_tasks import deduplicate_version
from opencareerbazaar_ingestion import RawArtifactStore, load_portal_config
from opencareerbazaar_llm_gateway import LiteLLMCompletionClient
from opencareerbazaar_normalization import (
    EnumFuzzyDefaults,
    FieldMappingConfig,
    load_normalization_configs,
    NormalizationPipeline,
    NormalizedJobVersion,
)
from opencareerbazaar_shared.logging import get_logger, portal_log_scope

NORMALIZER_VERSION = "0.2.0"


class NormalizationConfigError(Exception):
    """Permanent config error — won't fix itself, so don't autoretry."""


def _run_normalization_pipeline(
    *,
    envelope: dict[str, Any],
    config: FieldMappingConfig,
    normalizer_version: str,
    company_name: str | None = None,
) -> NormalizedJobVersion:
    """Build the normalization pipeline with an injected completion client and run it.

    The LiteLLM completion client is created per call and closed when the
    context exits; portals without an ``llm`` strategy never invoke it.
    """
    with LiteLLMCompletionClient(
        base_url=settings.litellm_base_url,
        api_key=settings.litellm_master_key,
        timeout_seconds=settings.llm_completion_timeout_seconds,
    ) as completion_client:
        pipeline = NormalizationPipeline(
            normalizer_version=normalizer_version,
            enum_fuzzy_defaults=EnumFuzzyDefaults(
                max_l_dist=settings.fuzzy_enum_max_dist,
                min_length=settings.fuzzy_min_length,
            ),
            completion_client=completion_client,
            completion_model=settings.default_chat_model,
        )
        return pipeline.run(envelope=envelope, config=config, company_name=company_name)


_AtsRuntime = tuple[dict[str, str], frozenset[str]]
_ats_runtime_cache: dict[str, tuple[tuple[float, int], _AtsRuntime]] = {}


def _ats_runtime(path: Path) -> _AtsRuntime:
    """``(ats_systems_by_portal, active_ats_systems)`` for a portals config.

    Parsing + validating the whole portals document on every listing task is
    wasteful, so the derived ATS facts are cached per process keyed by path and
    invalidated when the file's ``(mtime, size)`` changes — the size guards
    against an edit made within one ``mtime`` tick on a coarse-resolution
    filesystem.

    ``ats_systems_by_portal`` is drawn from *all* portals (a listing from an ATS-board
    portal must never self-skip, even if that portal is currently disabled),
    whereas ``active_ats_systems`` is drawn from *enabled* portals only (an
    aggregator listing is skipped only for a system we are actively ingesting).

    The module-level cache is unguarded: that is safe under Celery's prefork
    (process-per-worker) pool, and benign even under a thread pool because the
    recompute is pure and idempotent — a race just recomputes the same value.
    """
    config_path, stat = os.fspath(path), path.stat()
    stamp = (stat.st_mtime, stat.st_size)
    cached = _ats_runtime_cache.get(config_path)
    if cached is not None and cached[0] == stamp:
        return cached[1]
    doc = load_portal_config(config_path)
    runtime: _AtsRuntime = (
        {p.id: p.ats.system for p in doc.portals if p.ats is not None},
        frozenset(p.ats.system for p in doc.enabled_portals() if p.ats is not None),
    )
    _ats_runtime_cache[config_path] = (stamp, runtime)
    return runtime


def _ats_detection_for(
    session: Session,
    *,
    portal_id: str,
    configs: dict[str, FieldMappingConfig],
    envelope: dict[str, Any],
    runtime: _AtsRuntime,
) -> AtsDetectionResult:
    """Compute the pre-normalization ATS skip decision for a scraped listing."""
    ats_systems, active_ats = runtime
    with portal_log_scope(portal_id):
        return AtsDetectionService(session).detect(
            is_ats_portal=portal_id in ats_systems,
            active_ats_systems=set(active_ats),
            envelope=envelope,
            config=configs[portal_id],
            canonical_url=envelope.get("canonical_url", ""),
        )


def _board_company(
    session: Session,
    *,
    snapshot: ing.RawListingSnapshot,
    ats_system: str | None,
) -> Company | None:
    """The company whose ATS board this snapshot was scraped from, if any."""
    if ats_system is None or snapshot.scrape_job_uid is None:
        return None
    slug = session.scalar(
        select(ing.ScrapeJob.ats_slug).where(ing.ScrapeJob.id == snapshot.scrape_job_uid)
    )
    return CompanyResolver(session).by_ats_board(ats_system, slug) if slug else None


def _normalize_and_persist(  # noqa: PLR0913
    session: Session,
    *,
    envelope: dict[str, Any],
    config: FieldMappingConfig,
    normalizer_version: str,
    norm_job: ing.NormalizerJob,
    company: Company | None,
) -> JobVersion | None:
    """Normalize one listing and store it under ``company`` when its owner is known."""
    nv = _run_normalization_pipeline(
        envelope=envelope,
        config=config,
        normalizer_version=normalizer_version,
        company_name=company.display_name if company else None,
    )
    return NormalizationService(session).persist(
        nv=nv,
        normalizer_job_uid=norm_job.id,
        raw_snapshot_uid=norm_job.raw_snapshot_uid,
        company=company,
    )


def normalize_listing_callable(  # noqa: PLR0913
    *,
    normalizer_job_id: str,
    session_factory: Callable[[], Session] | None = None,
    artifact_store: RawArtifactStore | None = None,
    config_path: str | Path | None = None,
    normalizer_version: str = NORMALIZER_VERSION,
    enqueue_dedup_task: bool = True,
) -> None:
    """The actual work - separated for direct invocation in tests."""

    session_factory = session_factory or get_session_factory()
    artifact_store = artifact_store or build_raw_artifact_store()
    config_path = Path(config_path or settings.portals_config_path)
    job_uid = uuid.UUID(normalizer_job_id)

    with session_factory() as s:
        norm_job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == job_uid)).one()
        snapshot = s.scalars(
            select(ing.RawListingSnapshot).where(
                ing.RawListingSnapshot.id == norm_job.raw_snapshot_uid
            )
        ).one()
        portal = s.scalars(
            select(ing.IngestionPortal).where(ing.IngestionPortal.id == norm_job.portal_uid)
        ).one()

        # Bookkeeping commits before any work so a crash mid-pipeline
        # still leaves the DB record of this attempt. ``last_error`` and
        # ``completed_at`` are cleared so audit fields from a previous
        # failed attempt don't leak into the retry record.
        norm_job.status = "in_progress"
        norm_job.started_at = datetime.now(tz=timezone.utc)
        norm_job.attempts = (norm_job.attempts or 0) + 1
        norm_job.last_error = None
        norm_job.completed_at = None
        s.commit()

        task_log = get_logger("normalization", portal.portal_id)
        dedup_version_id: str | None = None
        try:
            configs = load_normalization_configs(config_path)
            if portal.portal_id not in configs:
                raise NormalizationConfigError(
                    f"no normalization config for portal {portal.portal_id!r}"
                )

            raw_result = artifact_store.get(snapshot.storage_key)
            envelope = raw_result.model_dump(mode="json")

            runtime = _ats_runtime(config_path)
            detection = _ats_detection_for(
                s,
                portal_id=portal.portal_id,
                configs=configs,
                envelope=envelope,
                runtime=runtime,
            )
            if detection.skipped:
                norm_job.status = "skipped"
                norm_job.completed_at = datetime.now(tz=timezone.utc)
                s.commit()
                task_log.info(
                    "normalization skipped (ATS detected)",
                    normalizer_job_id=str(job_uid),
                    reason=detection.reason,
                    ats_system=detection.ats_system,
                    ats_slug=detection.ats_slug,
                )
                return

            version = _normalize_and_persist(
                s,
                envelope=envelope,
                config=configs[portal.portal_id],
                normalizer_version=normalizer_version,
                norm_job=norm_job,
                company=_board_company(
                    s,
                    snapshot=snapshot,
                    ats_system=runtime[0].get(portal.portal_id),
                ),
            )
            norm_job.status = "completed"
            norm_job.completed_at = datetime.now(tz=timezone.utc)
            s.commit()
            if version is not None:
                dedup_version_id = str(version.id)
        except Exception as exc:  # noqa: BLE001
            task_log.error("normalization failed", normalizer_job_id=str(job_uid), exc=exc)
            s.rollback()
            norm_job.status = "failed"
            norm_job.last_error = str(exc)[:1000]
            norm_job.completed_at = datetime.now(tz=timezone.utc)
            s.commit()
            if not isinstance(exc, NormalizationConfigError):
                # Missing/invalid portal config is permanent; surfacing
                # it via Celery autoretry would just burn 3 retries
                # before reporting the same error. Other exceptions are
                # potentially transient (network, DB) so we re-raise.
                raise

        if dedup_version_id is not None and enqueue_dedup_task:
            try:
                deduplicate_version.delay(dedup_version_id)
            except Exception:  # noqa: BLE001
                task_log.warn(
                    "dedup enqueue failed; PENDING DedupJob will be redriven "
                    "by drain_stalled_outboxes",
                    version_id=dedup_version_id,
                )


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.normalization_tasks.normalize_listing",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def normalize_listing(normalizer_job_id: str) -> None:
    normalize_listing_callable(normalizer_job_id=normalizer_job_id)
