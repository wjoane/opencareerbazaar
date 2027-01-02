"""Periodic safety net that redrives stalled outbox rows.

The pipeline hands work between stages through outbox tables, each with a status
state machine: ``normalizer_jobs -> dedup_jobs -> enhancer_jobs``, plus the
standalone ``match_scoring_jobs`` scoring outbox (M27). A row
is normally enqueued onto Celery by the previous stage (``.delay``). Two failure
modes leave a row in a non-terminal state with **no in-flight task**:

* the enqueue itself was lost (broker hiccup after the row was committed); or
* a worker died mid-task, stranding the row ``in_progress`` forever.

``drain_stalled_outboxes`` is a beat-scheduled task that finds such rows — those
whose last state change is older than ``OUTBOX_STALE_AFTER_SECONDS`` — and
re-enqueues them. The staleness window keeps it from racing healthy in-flight
work (normal hops finish in seconds). FAILED rows are redriven too, but only
while under ``OUTBOX_DRAIN_MAX_ATTEMPTS`` so a genuine poison message eventually
stops looping instead of being re-enqueued forever.

Each redrive marks the row ``in_progress`` with a fresh activity timestamp before
enqueuing (outbox pattern: persist intent, then publish). If the publish fails,
the row simply falls back into the stalled set on a later tick — self-healing.
The downstream tasks are idempotent (gap-fill / reset-in-place), so a duplicate
dispatch is harmless.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.db.session import get_session_factory
from app.models import (
    cluster as cluster_models,
    enhancement as enh_models,
    ingestion as ing,
    matching as matching_models,
)
from app.workers.celery_app import celery_app
from app.workers.dedup_tasks import deduplicate_version
from app.workers.enhancement_tasks import enhance_cluster
from app.workers.matching_tasks import score_match
from app.workers.normalization_tasks import normalize_listing
from opencareerbazaar_deduplication import DedupJobStatus
from opencareerbazaar_shared.logging import get_logger

log = get_logger("api", "general")


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


@dataclass(frozen=True)
class _OutboxSpec:
    """How to find, re-mark, and re-enqueue stalled rows for one outbox table.

    ``last_change`` columns are coalesced (most-recent first) into the single
    timestamp the staleness window is measured against; ``requeue`` mutates a row
    into a clean in-flight re-attempt so it leaves that window and is not
    re-selected on the next tick.
    """

    label: str
    model: type[Any]
    status_col: Any
    last_change: tuple[Any, ...]
    attempts_col: Any
    redrivable_states: tuple[Any, ...]
    failed_state: Any
    id_for_task: Callable[[Any], str]
    enqueue: Callable[[str], Any]
    requeue: Callable[[Any, datetime], None]


def _requeue_normalizer(row: ing.NormalizerJob, now: datetime) -> None:
    row.status = "in_progress"
    row.started_at = now
    row.completed_at = None


def _requeue_enhancer(row: enh_models.EnhancerJob, now: datetime) -> None:
    row.status = enh_models.EnhancerJobStatus.IN_PROGRESS
    row.started_at = now
    row.completed_at = None


def _requeue_dedup(row: cluster_models.DedupJob, now: datetime) -> None:
    row.status = DedupJobStatus.IN_PROGRESS
    row.enqueued_at = now
    row.processed_at = None


def _requeue_match_scoring(row: matching_models.MatchScoringJob, now: datetime) -> None:
    row.status = matching_models.MatchScoringJobStatus.IN_PROGRESS
    row.started_at = now
    row.completed_at = None


_OUTBOX_SPECS: tuple[_OutboxSpec, ...] = (
    _OutboxSpec(
        label="normalizer_jobs",
        model=ing.NormalizerJob,
        status_col=ing.NormalizerJob.status,
        last_change=(
            ing.NormalizerJob.completed_at,
            ing.NormalizerJob.started_at,
            ing.NormalizerJob.created_at,
        ),
        attempts_col=ing.NormalizerJob.attempts,
        redrivable_states=("queued", "in_progress"),
        failed_state="failed",
        id_for_task=lambda row: str(row.id),
        enqueue=lambda task_id: normalize_listing.delay(task_id),
        requeue=_requeue_normalizer,
    ),
    _OutboxSpec(
        label="dedup_jobs",
        model=cluster_models.DedupJob,
        status_col=cluster_models.DedupJob.status,
        last_change=(
            cluster_models.DedupJob.processed_at,
            cluster_models.DedupJob.enqueued_at,
        ),
        attempts_col=cluster_models.DedupJob.attempt_count,
        redrivable_states=(DedupJobStatus.PENDING, DedupJobStatus.IN_PROGRESS),
        failed_state=DedupJobStatus.FAILED,
        id_for_task=lambda row: str(row.job_version_id),
        enqueue=lambda task_id: deduplicate_version.delay(task_id),
        requeue=_requeue_dedup,
    ),
    _OutboxSpec(
        label="enhancer_jobs",
        model=enh_models.EnhancerJob,
        status_col=enh_models.EnhancerJob.status,
        last_change=(
            enh_models.EnhancerJob.completed_at,
            enh_models.EnhancerJob.started_at,
            enh_models.EnhancerJob.enqueued_at,
        ),
        attempts_col=enh_models.EnhancerJob.attempts,
        redrivable_states=(
            enh_models.EnhancerJobStatus.QUEUED,
            enh_models.EnhancerJobStatus.IN_PROGRESS,
        ),
        failed_state=enh_models.EnhancerJobStatus.FAILED,
        id_for_task=lambda row: str(row.cluster_id),
        enqueue=lambda task_id: enhance_cluster.delay(task_id),
        requeue=_requeue_enhancer,
    ),
    _OutboxSpec(
        label="match_scoring_jobs",
        model=matching_models.MatchScoringJob,
        status_col=matching_models.MatchScoringJob.status,
        last_change=(
            matching_models.MatchScoringJob.completed_at,
            matching_models.MatchScoringJob.started_at,
            matching_models.MatchScoringJob.enqueued_at,
        ),
        attempts_col=matching_models.MatchScoringJob.attempts,
        redrivable_states=("queued", "in_progress"),
        failed_state="failed",
        id_for_task=lambda row: str(row.id),
        enqueue=lambda task_id: score_match.delay(task_id),
        requeue=_requeue_match_scoring,
    ),
)


def _drain_one(
    s: Session,
    spec: _OutboxSpec,
    *,
    now: datetime,
    cutoff: datetime,
    max_attempts: int,
    batch_size: int,
    enqueue: bool,
) -> int:
    """Redrive up to ``batch_size`` stalled rows for one outbox; return the count."""
    last_change = func.coalesce(*spec.last_change)
    stmt = (
        select(spec.model)
        .where(
            last_change < cutoff,
            or_(
                spec.status_col.in_(spec.redrivable_states),
                and_(
                    spec.status_col == spec.failed_state,
                    spec.attempts_col < max_attempts,
                ),
            ),
        )
        .order_by(last_change)
        .limit(batch_size)
    )
    rows = list(s.scalars(stmt))
    task_ids = [spec.id_for_task(row) for row in rows]
    for row in rows:
        spec.requeue(row, now)
    s.commit()

    if enqueue:
        for task_id in task_ids:
            try:
                spec.enqueue(task_id)
            except Exception:  # noqa: BLE001
                log.warn(
                    "outbox redrive enqueue failed; row will be retried next tick",
                    outbox=spec.label,
                    task_id=task_id,
                )
    return len(task_ids)


def drain_stalled_outboxes_callable(
    *,
    session_factory: Callable[[], Session] | None = None,
    now: datetime | None = None,
    enqueue: bool = True,
    stale_after_seconds: float | None = None,
    max_attempts: int | None = None,
    batch_size: int | None = None,
) -> dict[str, int]:
    """Redrive stalled rows across every outbox; return per-table redrive counts."""
    session_factory = session_factory or get_session_factory()
    now = now or _utcnow()
    stale_after = (
        settings.outbox_stale_after_seconds if stale_after_seconds is None else stale_after_seconds
    )
    max_attempts = settings.outbox_drain_max_attempts if max_attempts is None else max_attempts
    batch_size = settings.outbox_drain_batch_size if batch_size is None else batch_size
    cutoff = now - timedelta(seconds=stale_after)

    counts: dict[str, int] = {}
    with session_factory() as s:
        for spec in _OUTBOX_SPECS:
            counts[spec.label] = _drain_one(
                s,
                spec,
                now=now,
                cutoff=cutoff,
                max_attempts=max_attempts,
                batch_size=batch_size,
                enqueue=enqueue,
            )

    total = sum(counts.values())
    if total:
        log.info(
            "outbox drain redriven",
            total=total,
            normalizer_jobs=counts["normalizer_jobs"],
            dedup_jobs=counts["dedup_jobs"],
            enhancer_jobs=counts["enhancer_jobs"],
            match_scoring_jobs=counts["match_scoring_jobs"],
        )
    return counts


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.outbox_tasks.drain_stalled_outboxes",
    bind=False,
)
def drain_stalled_outboxes() -> dict[str, int]:
    """Beat-driven safety net: re-enqueue stalled normalizer/dedup/enhancer rows."""
    return drain_stalled_outboxes_callable()
