"""MatchFeedbackService: set, clear, and idempotently replay match feedback.

Backs the feedback endpoint (M28-T2). Every operation is ownership-scoped: the
target profile must belong to the service's ``user_id`` and not be soft-deleted,
mirroring :class:`app.services.matching.query_service.MatchQueryService`.

Setting 👍/👎/dismiss overrides the stored ``score`` (``up`` → ``1.000``,
``down``/``dismissed`` → ``0.000``) and stamps ``source=feedback`` with the
feedback value and timestamp. The preserved ``subscores`` and ``rationale`` are
never modified, so clearing can recompute the original overall from them via
:func:`compute_overall` with the current weights. Clearing restores ``source``
to the model/LLM origin — always ``llm`` until the ``model_version_id`` column
arrives in M29 — and drops the feedback fields.

Drift bookkeeping (M30-T1): setting feedback is a training label, so it stamps
``label_updated_at = now``. When the row was model-scored (``source == model``),
its current machine ``score`` is copied into ``model_predicted`` before being
overwritten — the model's prediction at label time, captured without reloading
the artifact. LLM-sourced rows leave ``model_predicted`` NULL: no model
prediction is available for them here. Clearing a label removes it rather than
creating one, so it leaves both ``label_updated_at`` and ``model_predicted``
untouched.

Operations are idempotent: replaying the state a row is already in makes no
change (and does not bump ``updated_at``). Clearing a row whose ``subscores``
is ``NULL`` raises :class:`SubscoresUnavailableError`; a recompute that finds no
scorable dimension surfaces :class:`NoScorableDimensionsError` from the scoring
core. Both map to 409 at the router.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.documents import UserProfile
from app.models.matching import MatchFeedback, MatchScore, MatchScoreSource
from app.services.matching.ownership import require_owned_profile
from app.services.matching.weights import build_match_weights
from opencareerbazaar_matching import MatchSubscores, compute_overall

_FEEDBACK_SCORES: dict[MatchFeedback, Decimal] = {
    MatchFeedback.UP: Decimal("1.000"),
    MatchFeedback.DOWN: Decimal("0.000"),
    MatchFeedback.DISMISSED: Decimal("0.000"),
}


class MatchScoreNotFoundError(LookupError):
    """No persisted score exists for the requested ``(profile, cluster)`` pair."""


class SubscoresUnavailableError(RuntimeError):
    """Feedback cannot be cleared because no ``subscores`` were preserved."""


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class MatchFeedbackService:
    """Record and clear user feedback on a single match score."""

    def __init__(self, session: Session, user_id: uuid.UUID) -> None:
        self._s = session
        self._user_id = user_id

    def set_feedback(
        self,
        profile_id: uuid.UUID,
        cluster_id: uuid.UUID,
        feedback: MatchFeedback | None,
    ) -> MatchScore:
        """Set (or clear, when *feedback* is ``None``) the score's feedback.

        Raises :class:`ProfileNotFoundError` for a foreign/missing/deleted
        profile, :class:`MatchScoreNotFoundError` when no score row exists,
        :class:`SubscoresUnavailableError` when clearing a row without preserved
        subscores, and :class:`NoScorableDimensionsError` when a clear recompute
        finds no scorable dimension. Replaying the current state is a no-op.
        """
        self._require_owned_profile(profile_id)
        score = self._load_score(profile_id, cluster_id)

        if feedback is None:
            if score.feedback is None:
                return score
            self._clear(score)
        else:
            if score.feedback == feedback:
                return score
            self._apply(score, feedback)

        self._s.commit()
        return score

    def _apply(self, score: MatchScore, feedback: MatchFeedback) -> None:
        now = _utcnow()
        if score.source == MatchScoreSource.MODEL:
            score.model_predicted = score.score
        score.score = _FEEDBACK_SCORES[feedback]
        score.source = MatchScoreSource.FEEDBACK
        score.feedback = feedback
        score.feedback_at = now
        score.label_updated_at = now

    def _clear(self, score: MatchScore) -> None:
        if score.subscores is None:
            raise SubscoresUnavailableError(
                "cannot clear feedback: no subscores preserved to recompute from"
            )
        subscores = MatchSubscores.model_validate(score.subscores)
        score.score = compute_overall(subscores, build_match_weights())
        score.source = MatchScoreSource.LLM
        score.feedback = None
        score.feedback_at = None

    def _load_score(
        self, profile_id: uuid.UUID, cluster_id: uuid.UUID
    ) -> MatchScore:
        score = self._s.scalars(
            select(MatchScore).where(
                MatchScore.profile_id == profile_id,
                MatchScore.cluster_id == cluster_id,
            )
        ).first()
        if score is None:
            raise MatchScoreNotFoundError(
                f"no match score for profile {profile_id} and cluster {cluster_id}"
            )
        return score

    def _require_owned_profile(self, profile_id: uuid.UUID) -> UserProfile:
        return require_owned_profile(self._s, self._user_id, profile_id)


__all__ = [
    "MatchFeedbackService",
    "MatchScoreNotFoundError",
    "SubscoresUnavailableError",
]
