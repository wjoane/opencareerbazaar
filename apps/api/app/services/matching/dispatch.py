"""MatchScoringDispatchService: enqueue LLM scoring jobs for a profile's filter.

Backfill (M27-T5) is the one-shot half of match-scoring dispatch: when a
finalized profile saves (or re-saves) its match filter, score the newest
clusters the filter now selects that have not been scored yet, capped at
``settings.matching_profile_scoring_cap``. The continuous dispatch tick
(M27-T6, :meth:`MatchScoringDispatchService.dispatch_new_clusters`) is the
steady-state half; it reuses the same candidate-selection and persist-then-publish
helpers here, so the insert/enqueue split is kept independent of how the
candidate cluster ids were chosen.

The tick decouples enhancement from matching: rather than the enhancement stage
enqueueing scoring work, a beat-scheduled tick reads the newest
``enhancer_jobs.completed_at`` past a stored watermark (the
``match_dispatch_state`` singleton) and scores those freshly enhanced clusters
against every finalized profile's stored filter. The watermark is advanced only
to the greatest ``completed_at`` actually observed in the candidate set, never to
wall-clock ``now()``: ``completed_at`` is stamped before its commit and commit
order across concurrent enhancement workers is not guaranteed, so a
wall-clock advance could leap past a not-yet-committed row and skip it forever.
The narrower residual race — a row committing after this tick's snapshot with a
``completed_at`` at or below the observed maximum — is accepted: a re-merge
resets the cluster's enhancer row with a fresh ``completed_at`` (re-entering it
as a candidate) and a profile filter re-save backfills it, and with no
candidates at all the watermark is left untouched rather than advanced.

Persist-then-publish: rows are inserted and committed *before* any Celery
``.delay`` fires, so a lost enqueue leaves a durable ``queued`` outbox row that
the periodic outbox drain redrives. The reverse order could publish a task id
that has no backing row.

Deduplication is the ``match_scoring_jobs`` ``UNIQUE (profile_id, cluster_id)``
constraint plus ``ON CONFLICT DO NOTHING``: a pair that already has *any* outbox
row is skipped, so a queued/in-progress pair is not re-enqueued. A pair whose
outbox row is ``failed`` or ``completed`` (but that still has no ``match_scores``
row — e.g. after a permanent scoring failure) is likewise not re-enqueued by
backfill; that is accepted v1 behavior, since the outbox drain redrives such rows
under the retry cap. Already-scored pairs are excluded up front by the
``NOT EXISTS match_scores`` predicate.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Callable

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.cluster import JobCluster
from app.models.documents import ProfileStatus, UserProfile
from app.models.enhancement import EnhancerJob, EnhancerJobStatus
from app.models.matching import (
    MatchDispatchState,
    MatchScore,
    MatchScoringJob,
    MatchScoringJobStatus,
    ProfileMatchFilter,
)
from app.schemas.clusters import ClusterFilters
from app.services.clusters import apply_cluster_filters, session_dialect
from opencareerbazaar_shared.logging import get_logger

log = get_logger("matching", "general")

EnqueueScore = Callable[[uuid.UUID], Any]

_DISPATCH_STATE_ID = 1
_ENHANCED_STATUSES = (EnhancerJobStatus.COMPLETED, EnhancerJobStatus.SKIPPED)


class MatchScoringDispatchService:
    """Select unscored clusters for a profile's filter and enqueue scoring jobs."""

    def __init__(self, session: Session, *, enqueue_score: EnqueueScore) -> None:
        self._s = session
        self._enqueue = enqueue_score

    def backfill_profile(self, profile_id: uuid.UUID) -> list[uuid.UUID]:
        """Enqueue scoring jobs for the newest unscored clusters of *profile_id*.

        Loads the profile's stored match filter, selects up to
        ``matching_profile_scoring_cap`` matching clusters ordered newest-first
        that have no ``match_scores`` row, inserts one ``match_scoring_jobs`` row
        per pair (``ON CONFLICT DO NOTHING``), commits, then publishes one Celery
        task per inserted row. Returns the ids of the inserted outbox rows.

        A profile with no stored filter is a no-op (returns ``[]``); the caller
        is expected to only invoke this for finalized profiles that have saved a
        filter.
        """
        filters = self._load_filter(profile_id)
        if filters is None:
            return []

        cluster_ids = self._candidate_cluster_ids(profile_id, filters)
        if not cluster_ids:
            log.info("match backfill: no unscored clusters", profile_id=str(profile_id))
            return []

        job_ids = self._insert_jobs(profile_id, cluster_ids)
        self._s.commit()

        self._publish(job_ids)

        log.info(
            "match backfill enqueued",
            profile_id=str(profile_id),
            candidates=len(cluster_ids),
            enqueued=len(job_ids),
        )
        return job_ids

    def dispatch_new_clusters(self) -> list[uuid.UUID]:
        """Score newly enhanced clusters against every finalized profile's filter.

        The steady-state tick (M27-T6). Reads the ``match_dispatch_state``
        watermark, collects the clusters whose enhancement ``completed_at`` is
        newer than it (``completed``/``skipped`` — a portal configured without
        enhancement still stamps ``skipped``), and for each finalized, non-deleted
        profile with a stored filter inserts one ``match_scoring_jobs`` row per
        unscored matching pair (``ON CONFLICT DO NOTHING``, **uncapped**). The
        watermark advance and the inserts share one transaction; the Celery
        enqueue fires only after the commit (persist-then-publish). Returns the
        ids of the inserted outbox rows.

        No candidates → no-op: the watermark is left untouched so a later
        enhancement whose ``completed_at`` predates a hypothetical wall-clock
        advance is never skipped (see the module docstring). A profile whose
        stored filter no longer validates is logged and skipped rather than
        crashing the whole tick.
        """
        state = self._s.get(MatchDispatchState, _DISPATCH_STATE_ID)
        watermark = state.enhancer_watermark if state is not None else None

        candidate_ids, max_completed = self._enhanced_since(watermark)
        if not candidate_ids:
            return []

        job_ids: list[uuid.UUID] = []
        for profile_id, filters in self._finalized_profiles_with_filters():
            cluster_ids = self._tick_cluster_ids(profile_id, filters, candidate_ids)
            if cluster_ids:
                job_ids.extend(self._insert_jobs(profile_id, cluster_ids))

        if state is not None:
            state.enhancer_watermark = max_completed
        self._s.commit()

        self._publish(job_ids)

        log.info(
            "match dispatch tick",
            candidate_clusters=len(candidate_ids),
            enqueued=len(job_ids),
        )
        return job_ids

    def _publish(self, job_ids: list[uuid.UUID]) -> None:
        """Publish the committed rows; the outbox drainer sends what a broker outage left."""
        for published, job_id in enumerate(job_ids):
            try:
                self._enqueue(job_id)
            except Exception as exc:  # noqa: BLE001
                log.warn(
                    "match scoring publish failed, rows left to the outbox drainer",
                    unpublished=len(job_ids) - published,
                    exc=exc,
                )
                return

    def _enhanced_since(
        self, watermark: datetime | None
    ) -> tuple[list[uuid.UUID], datetime | None]:
        """Return distinct enhanced cluster ids past *watermark* and their max ``completed_at``.

        ``watermark`` ``None`` selects every enhanced cluster (first ever tick).
        """
        stmt = select(EnhancerJob.cluster_id, EnhancerJob.completed_at).where(
            EnhancerJob.status.in_([s.value for s in _ENHANCED_STATUSES]),
            EnhancerJob.completed_at.is_not(None),
        )
        if watermark is not None:
            stmt = stmt.where(EnhancerJob.completed_at > watermark)
        rows = self._s.execute(stmt).all()
        if not rows:
            return [], None
        cluster_ids = list({row.cluster_id for row in rows})
        max_completed = max(row.completed_at for row in rows)
        return cluster_ids, max_completed

    def _finalized_profiles_with_filters(
        self,
    ) -> list[tuple[uuid.UUID, ClusterFilters]]:
        """Yield ``(profile_id, filters)`` for finalized, non-deleted, filtered profiles.

        A stored filter that no longer validates against ``ClusterFilters`` (enum
        drift) is skipped with a warn log so one broken profile cannot abort the
        tick for the rest.
        """
        rows = self._s.execute(
            select(ProfileMatchFilter.profile_id, ProfileMatchFilter.filters)
            .join(UserProfile, UserProfile.id == ProfileMatchFilter.profile_id)
            .where(
                UserProfile.status == ProfileStatus.FINALIZED,
                UserProfile.deleted_at.is_(None),
            )
        ).all()
        result: list[tuple[uuid.UUID, ClusterFilters]] = []
        for profile_id, raw_filters in rows:
            try:
                result.append((profile_id, ClusterFilters.model_validate(raw_filters)))
            except ValidationError as err:
                log.warn(
                    "match dispatch: stored filter no longer valid, skipping profile",
                    profile_id=str(profile_id),
                    exc=err,
                )
        return result

    def _tick_cluster_ids(
        self,
        profile_id: uuid.UUID,
        filters: ClusterFilters,
        candidate_ids: list[uuid.UUID],
    ) -> list[uuid.UUID]:
        """Unscored matching cluster ids for *profile_id* within *candidate_ids* (uncapped)."""
        stmt = self._unscored_matching_select(profile_id, filters).where(
            JobCluster.id.in_(candidate_ids)
        )
        return list(self._s.scalars(stmt).all())

    def _load_filter(self, profile_id: uuid.UUID) -> ClusterFilters | None:
        row = self._s.scalars(
            select(ProfileMatchFilter).where(
                ProfileMatchFilter.profile_id == profile_id
            )
        ).first()
        if row is None:
            return None
        return ClusterFilters.model_validate(row.filters)

    def _unscored_matching_select(
        self, profile_id: uuid.UUID, filters: ClusterFilters
    ) -> Any:
        """Select ``JobCluster.id`` matching *filters* with no ``match_scores`` row.

        The shared core of both dispatch paths: backfill adds a newest-first cap,
        the tick restricts it to the freshly enhanced candidate id set.
        """
        already_scored = (
            select(MatchScore.id)
            .where(
                MatchScore.profile_id == profile_id,
                MatchScore.cluster_id == JobCluster.id,
            )
            .exists()
        )
        return apply_cluster_filters(
            select(JobCluster.id).where(~already_scored),
            filters,
            dialect=session_dialect(self._s),
        )

    def _candidate_cluster_ids(
        self, profile_id: uuid.UUID, filters: ClusterFilters
    ) -> list[uuid.UUID]:
        stmt = (
            self._unscored_matching_select(profile_id, filters)
            .order_by(JobCluster.created_at.desc())
            .limit(settings.matching_profile_scoring_cap)
        )
        return list(self._s.scalars(stmt).all())

    def _insert_jobs(
        self, profile_id: uuid.UUID, cluster_ids: list[uuid.UUID]
    ) -> list[uuid.UUID]:
        insert = self._insert_construct()
        now = datetime.now(tz=timezone.utc)
        rows = [
            {
                "id": uuid.uuid4(),
                "profile_id": profile_id,
                "cluster_id": cluster_id,
                "status": MatchScoringJobStatus.QUEUED.value,
                "attempts": 0,
                "enqueued_at": now,
            }
            for cluster_id in cluster_ids
        ]
        stmt = (
            insert(MatchScoringJob)
            .values(rows)
            .on_conflict_do_nothing(
                index_elements=[
                    MatchScoringJob.profile_id,
                    MatchScoringJob.cluster_id,
                ]
            )
            .returning(MatchScoringJob.id)
        )
        return list(self._s.scalars(stmt).all())

    def _insert_construct(self) -> Any:
        if session_dialect(self._s) == "postgresql":
            return pg_insert
        return sqlite_insert
