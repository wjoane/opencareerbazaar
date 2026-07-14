"""MatchMaintenanceService: drift-triggered retrain decisions (M30-T2).

The maintenance beat (``matching_maintenance``) asks this service which
profiles have drifted far enough from their live model to warrant a retrain.
A profile has *drifted* when enough fresh labels disagree with what the active
model predicted at label time:

- **Baseline (anti-hot-loop).** Only labels newer than the last train *attempt*
  count. The last attempt is ``GREATEST(active.trained_at, MAX(trained_at) over
  REJECTED candidates)`` — a rejected retrain consumes its labels just like an
  accepted one, so the same divergent batch cannot re-trigger a retrain the
  quality gate already turned down. A rejected candidate that never trained
  (label-floor rejection) has ``trained_at IS NULL`` and is ignored, so it
  cannot poison the baseline. With no prior train attempt the baseline is
  ``None`` and every label counts. The baseline is computed as plain scalar
  queries and reduced in Python to stay dialect-agnostic (sqlite in tests,
  PostgreSQL in production) — no ``GREATEST`` / ``FILTER`` / ``-infinity``.
- **Divergence count.** ``match_scores`` rows with ``source IN (llm, feedback)``,
  a recorded ``model_predicted``, ``label_updated_at`` past the baseline, and
  ``abs(score - model_predicted)`` beyond ``matching_drift_delta``. At
  ``matching_drift_min_labels`` such rows the profile has drifted; the M29
  quality gate still decides whether the retrain is actually accepted.

Only profiles with an ``ACTIVE`` model are drift-checked. ``drifted_profile_ids``
additionally skips a profile with a ``CANDIDATE`` younger than
:data:`~app.services.matching.training_service.CANDIDATE_GUARD_WINDOW`: the
train task would skip a concurrent run anyway, but the maintenance tick should
not re-enqueue every hour while a train is in flight.

The M30-T3 LLM trickle also lives here. Once a model takes over scoring it stops
producing training labels, so :meth:`~MatchMaintenanceService.trickle_due_score_ids`
selects, per finalized active-model profile at most once every
:data:`TRICKLE_WINDOW`, the ``matching_trickle_daily_budget`` least-confident
model scores (``abs(score - 0.5)`` ascending) still open to feedback, for the
maintenance tick to re-judge with the LLM. :meth:`mark_trickle_ran` stamps the
per-profile ``match_trickle_state`` bookkeeping so a profile is not re-scanned
every tick — including one that had zero eligible rows (a run still happened).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.documents import ProfileStatus, UserProfile
from app.models.matching import (
    MatchModel,
    MatchModelStatus,
    MatchScore,
    MatchScoreSource,
    MatchTrickleState,
)
from app.services.matching.training_service import CANDIDATE_GUARD_WINDOW

# How long a profile's daily LLM trickle rests between runs. A profile is due for
# a trickle again once its ``match_trickle_state.last_run_at`` is older than this.
TRICKLE_WINDOW = timedelta(hours=24)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class MatchMaintenanceService:
    """Decide which profiles should be retrained on model drift (see module docs)."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def drifted_profile_ids(self) -> list[uuid.UUID]:
        """Active-model profiles that have drifted and have no train in flight.

        The set the maintenance tick enqueues ``train_match_model`` for: a
        profile is included when it has an active model, no ``CANDIDATE`` inside
        the guard window, and its fresh divergent-label count crosses
        ``matching_drift_min_labels``.
        """
        active_profile_ids = list(
            self._s.scalars(
                select(MatchModel.profile_id).where(
                    MatchModel.status == MatchModelStatus.ACTIVE
                )
            ).all()
        )
        return [
            profile_id
            for profile_id in active_profile_ids
            if not self._has_young_candidate(profile_id)
            and self.check_drift(profile_id)
        ]

    def check_drift(self, profile_id: uuid.UUID) -> bool:
        """Whether *profile_id* has enough fresh labels diverging from its model.

        ``False`` when the profile has no active model. Anti-hot-loop: labels at
        or before the last train attempt (accepted or rejected) never count.
        """
        return (
            self.pending_drift_count(profile_id) >= settings.matching_drift_min_labels
        )

    def pending_drift_count(self, profile_id: uuid.UUID) -> int:
        """Fresh divergent-label count for the profile's active model.

        ``0`` when the profile has no active model. The baseline (last train
        attempt) is computed internally; only labels newer than it count, so a
        batch a prior retrain already consumed is excluded. This is the raw
        count the drift check compares against ``matching_drift_min_labels`` and
        the admin overview surfaces as pending drift.
        """
        active = self._active_model(profile_id)
        if active is None:
            return 0
        baseline = self._drift_baseline(profile_id, active.trained_at)
        return self._divergent_label_count(profile_id, baseline)

    def _active_model(self, profile_id: uuid.UUID) -> MatchModel | None:
        return self._s.scalars(
            select(MatchModel).where(
                MatchModel.profile_id == profile_id,
                MatchModel.status == MatchModelStatus.ACTIVE,
            )
        ).first()

    def _drift_baseline(
        self, profile_id: uuid.UUID, active_trained_at: datetime | None
    ) -> datetime | None:
        """Latest train attempt for the profile, or ``None`` if none has trained.

        ``GREATEST`` of the active model's ``trained_at`` and the newest
        ``trained_at`` among rejected candidates, computed in Python so the query
        stays dialect-agnostic. Rejected candidates that never trained
        (``trained_at IS NULL``) are excluded and cannot poison the baseline.
        """
        rejected_max = self._s.scalar(
            select(func.max(MatchModel.trained_at)).where(
                MatchModel.profile_id == profile_id,
                MatchModel.status == MatchModelStatus.REJECTED,
                MatchModel.trained_at.is_not(None),
            )
        )
        attempts = [t for t in (active_trained_at, rejected_max) if t is not None]
        return max(attempts) if attempts else None

    def _divergent_label_count(
        self, profile_id: uuid.UUID, baseline: datetime | None
    ) -> int:
        """Count fresh label rows whose value diverges from the model prediction.

        The ``abs(score - model_predicted) > delta`` comparison runs in SQL and
        works on both dialects (``score`` / ``model_predicted`` are numeric).
        """
        stmt = select(func.count(MatchScore.id)).where(
            MatchScore.profile_id == profile_id,
            MatchScore.source.in_(
                [MatchScoreSource.LLM, MatchScoreSource.FEEDBACK]
            ),
            MatchScore.model_predicted.is_not(None),
            MatchScore.label_updated_at.is_not(None),
            func.abs(MatchScore.score - MatchScore.model_predicted)
            > settings.matching_drift_delta,
        )
        if baseline is not None:
            stmt = stmt.where(MatchScore.label_updated_at > baseline)
        return self._s.scalar(stmt) or 0

    def trickle_due_score_ids(self) -> dict[uuid.UUID, list[uuid.UUID]]:
        """Per due profile, the model score ids to re-judge with the LLM today.

        A profile is *due* when it is ``FINALIZED``, not soft-deleted, has an
        ``ACTIVE`` model, and its trickle has not run within :data:`TRICKLE_WINDOW`
        (``last_run_at`` NULL/absent or older than the window). For each due
        profile at most ``settings.matching_trickle_daily_budget`` model-scored
        rows still open to feedback are returned, least-confident first
        (``abs(score - 0.5)`` ascending; ``scored_at`` descending breaks ties
        deterministically).

        Every due profile appears as a key even when it has no eligible rows, so
        the caller stamps it via :meth:`mark_trickle_ran` and it is not
        re-scanned every tick. The caller must stamp and commit before enqueueing
        (persist-then-publish); a lost enqueue is re-picked the next day.
        """
        cutoff = _utcnow() - TRICKLE_WINDOW
        due_profile_ids = list(
            self._s.scalars(
                select(MatchModel.profile_id)
                .join(UserProfile, UserProfile.id == MatchModel.profile_id)
                .outerjoin(
                    MatchTrickleState,
                    MatchTrickleState.profile_id == MatchModel.profile_id,
                )
                .where(
                    MatchModel.status == MatchModelStatus.ACTIVE,
                    UserProfile.status == ProfileStatus.FINALIZED,
                    UserProfile.deleted_at.is_(None),
                    or_(
                        MatchTrickleState.last_run_at.is_(None),
                        MatchTrickleState.last_run_at < cutoff,
                    ),
                )
            ).all()
        )
        return {
            profile_id: self._least_confident_model_score_ids(profile_id)
            for profile_id in due_profile_ids
        }

    def _least_confident_model_score_ids(
        self, profile_id: uuid.UUID
    ) -> list[uuid.UUID]:
        return list(
            self._s.scalars(
                select(MatchScore.id)
                .where(
                    MatchScore.profile_id == profile_id,
                    MatchScore.source == MatchScoreSource.MODEL,
                    MatchScore.feedback.is_(None),
                )
                .order_by(
                    func.abs(MatchScore.score - 0.5).asc(),
                    MatchScore.scored_at.desc(),
                )
                .limit(settings.matching_trickle_daily_budget)
            ).all()
        )

    def mark_trickle_ran(self, profile_id: uuid.UUID) -> None:
        """Stamp ``match_trickle_state.last_run_at`` for *profile_id* (upsert).

        Does not commit — the maintenance tick commits the stamps for all due
        profiles in one transaction before it publishes any rescore task.
        """
        state = self._s.get(MatchTrickleState, profile_id)
        now = _utcnow()
        if state is None:
            self._s.add(MatchTrickleState(profile_id=profile_id, last_run_at=now))
        else:
            state.last_run_at = now

    def _has_young_candidate(self, profile_id: uuid.UUID) -> bool:
        guard_cutoff = _utcnow() - CANDIDATE_GUARD_WINDOW
        young = self._s.scalars(
            select(MatchModel.id).where(
                MatchModel.profile_id == profile_id,
                MatchModel.status == MatchModelStatus.CANDIDATE,
                MatchModel.created_at > guard_cutoff,
            )
        ).first()
        return young is not None


__all__ = ["MatchMaintenanceService"]
