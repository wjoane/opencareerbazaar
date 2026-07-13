from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from app.models.matching import (
    MatchFeedback,
    MatchScore,
    MatchScoreSource,
    ProfileMatchFilter,
)
from app.schemas.clusters import ClusterFilters, ClusterSummary


class MatchFilterResponse(BaseModel):
    profile_id: uuid.UUID
    filters: ClusterFilters
    updated_at: datetime

    @classmethod
    def from_model(
        cls, model: ProfileMatchFilter, filters: ClusterFilters
    ) -> "MatchFilterResponse":
        return cls(
            profile_id=model.profile_id,
            filters=filters,
            updated_at=model.updated_at,
        )


class MatchItem(ClusterSummary):
    """A scored cluster: the cluster summary plus its persisted match score.

    Extends :class:`ClusterSummary` so the cluster fields stay defined in one
    place; the extra fields carry the ``match_scores`` row for the pair.
    """

    score: Decimal
    subscores: dict[str, Any] | None
    rationale: str | None
    source: MatchScoreSource
    feedback: MatchFeedback | None
    scored_at: datetime

    @classmethod
    def from_score(
        cls,
        summary: ClusterSummary,
        score: MatchScore,
    ) -> "MatchItem":
        return cls(
            **summary.model_dump(),
            score=score.score,
            subscores=score.subscores,
            rationale=score.rationale,
            source=score.source,
            feedback=score.feedback,
            scored_at=score.scored_at,
        )


class MatchListResponse(BaseModel):
    total: int
    limit: int
    offset: int
    threshold: float
    items: list[MatchItem]


class MatchStatsResponse(BaseModel):
    scored: int
    pending: int
    failed: int
    by_source: dict[str, int]


class MatchFeedbackRequest(BaseModel):
    """Set feedback on a match (``null`` clears it back to the computed score)."""

    feedback: MatchFeedback | None


class MatchFeedbackResponse(BaseModel):
    """The mutated score row after applying or clearing feedback.

    Deliberately lighter than :class:`MatchItem` (no cluster summary): the
    feedback endpoint mutates only the score, and the T3 UI needs just the new
    ``score``/``source``/``feedback`` to reconcile its optimistic update — most
    importantly the overall recomputed from the preserved subscores on clear.
    """

    profile_id: uuid.UUID
    cluster_id: uuid.UUID
    score: Decimal
    source: MatchScoreSource
    feedback: MatchFeedback | None
    feedback_at: datetime | None
    scored_at: datetime

    @classmethod
    def from_score(cls, score: MatchScore) -> "MatchFeedbackResponse":
        return cls(
            profile_id=score.profile_id,
            cluster_id=score.cluster_id,
            score=score.score,
            source=score.source,
            feedback=score.feedback,
            feedback_at=score.feedback_at,
            scored_at=score.scored_at,
        )
