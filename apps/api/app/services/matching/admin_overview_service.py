"""MatchAdminOverviewService: per-profile matching-loop health (M30-T4).

Answers "is the matching loop healthy?" for the admin dashboard. For every
finalized, non-soft-deleted profile it assembles one row: label counts by
source, open-outbox depth, the active model's summary, the pending-drift count,
and when the LLM trickle last ran.

The metrics that fan out across all profiles at once (label counts, outbox
depth, active models, trickle state) are each one ``GROUP BY`` / keyed query so
the row count stays bounded regardless of profile count. Pending drift is the
one per-profile call, delegated to :class:`MatchMaintenanceService` so the drift
query is defined once; the number of finalized profiles is small.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.documents import ProfileStatus, UserProfile
from app.models.matching import (
    MatchModel,
    MatchModelStatus,
    MatchScore,
    MatchScoringJob,
    MatchScoringJobStatus,
    MatchTrickleState,
)
from app.schemas.admin import (
    MatchActiveModelSummary,
    MatchLabelCounts,
    MatchLastTrainingSummary,
    MatchOutboxDepth,
    MatchOverviewResponse,
    MatchProfileOverview,
)
from app.services.matching.maintenance_service import MatchMaintenanceService

_OPEN_OUTBOX_STATUSES = (
    MatchScoringJobStatus.QUEUED,
    MatchScoringJobStatus.IN_PROGRESS,
    MatchScoringJobStatus.FAILED,
)


class MatchAdminOverviewService:
    """Assemble the per-finalized-profile matching-loop health view."""

    def __init__(self, session: Session) -> None:
        self._s = session
        self._maintenance = MatchMaintenanceService(session)

    def overview(self) -> MatchOverviewResponse:
        profiles = self._finalized_profiles()
        profile_ids = [profile.id for profile in profiles]
        label_counts = self._label_counts_by_profile(profile_ids)
        outbox_depth = self._outbox_depth_by_profile(profile_ids)
        active_models = self._active_models_by_profile(profile_ids)
        last_trainings = self._last_trainings_by_profile(profile_ids)
        trickle_runs = self._trickle_runs_by_profile(profile_ids)
        rows = [
            MatchProfileOverview(
                profile_id=profile.id,
                profile_name=profile.name,
                label_counts=label_counts.get(profile.id, MatchLabelCounts()),
                outbox_depth=outbox_depth.get(profile.id, MatchOutboxDepth()),
                active_model=active_models.get(profile.id),
                last_training=last_trainings.get(profile.id),
                pending_drift_count=self._maintenance.pending_drift_count(profile.id),
                last_trickle_run_at=trickle_runs.get(profile.id),
            )
            for profile in profiles
        ]
        return MatchOverviewResponse(
            drift_min_labels=settings.matching_drift_min_labels,
            profiles=rows,
        )

    def _finalized_profiles(self) -> list[UserProfile]:
        return list(
            self._s.scalars(
                select(UserProfile)
                .where(
                    UserProfile.status == ProfileStatus.FINALIZED,
                    UserProfile.deleted_at.is_(None),
                )
                .order_by(UserProfile.name, UserProfile.id)
            ).all()
        )

    def _label_counts_by_profile(
        self, profile_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, MatchLabelCounts]:
        if not profile_ids:
            return {}
        rows = self._s.execute(
            select(MatchScore.profile_id, MatchScore.source, func.count())
            .where(MatchScore.profile_id.in_(profile_ids))
            .group_by(MatchScore.profile_id, MatchScore.source)
        ).all()
        by_source: dict[uuid.UUID, dict[str, int]] = {}
        for profile_id, source, count in rows:
            by_source.setdefault(profile_id, {})[source.value] = count
        return {
            profile_id: MatchLabelCounts(**counts)
            for profile_id, counts in by_source.items()
        }

    def _outbox_depth_by_profile(
        self, profile_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, MatchOutboxDepth]:
        if not profile_ids:
            return {}
        rows = self._s.execute(
            select(MatchScoringJob.profile_id, MatchScoringJob.status, func.count())
            .where(
                MatchScoringJob.profile_id.in_(profile_ids),
                MatchScoringJob.status.in_(_OPEN_OUTBOX_STATUSES),
            )
            .group_by(MatchScoringJob.profile_id, MatchScoringJob.status)
        ).all()
        by_status: dict[uuid.UUID, dict[str, int]] = {}
        for profile_id, status, count in rows:
            by_status.setdefault(profile_id, {})[str(status)] = count
        return {
            profile_id: MatchOutboxDepth(**counts)
            for profile_id, counts in by_status.items()
        }

    def _active_models_by_profile(
        self, profile_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, MatchActiveModelSummary]:
        if not profile_ids:
            return {}
        models = self._s.scalars(
            select(MatchModel).where(
                MatchModel.profile_id.in_(profile_ids),
                MatchModel.status == MatchModelStatus.ACTIVE,
            )
        ).all()
        return {
            model.profile_id: MatchActiveModelSummary(
                extractor=model.feature_extractor,
                holdout_mae=model.holdout_mae,
                holdout_r2=model.holdout_r2,
                trained_at=model.trained_at,
                label_count=model.label_count,
            )
            for model in models
        }

    def _last_trainings_by_profile(
        self, profile_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, MatchLastTrainingSummary]:
        if not profile_ids:
            return {}
        models = self._s.scalars(
            select(MatchModel)
            .where(MatchModel.profile_id.in_(profile_ids))
            .order_by(MatchModel.created_at)
        ).all()
        return {
            model.profile_id: MatchLastTrainingSummary(
                status=model.status, at=model.updated_at, holdout_r2=model.holdout_r2
            )
            for model in models
        }

    def _trickle_runs_by_profile(
        self, profile_ids: list[uuid.UUID]
    ) -> dict[uuid.UUID, datetime | None]:
        if not profile_ids:
            return {}
        states = self._s.scalars(
            select(MatchTrickleState).where(
                MatchTrickleState.profile_id.in_(profile_ids)
            )
        ).all()
        return {state.profile_id: state.last_run_at for state in states}


__all__ = ["MatchAdminOverviewService"]
