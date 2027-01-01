"""MatchQueryService: read a profile's persisted match scores.

Backs the matches page (M28-T1). Every operation is ownership-scoped: the target
profile must belong to the service's ``user_id`` and not be soft-deleted,
mirroring :class:`app.services.matching.filter_service.MatchFilterService`.

The list endpoint joins ``match_scores`` to ``job_clusters`` and re-applies the
profile's *current* stored filter via :func:`apply_cluster_filters`: narrowing
the filter hides rows from the page while the underlying ``match_scores`` rows
persist (a later widen re-surfaces them without re-scoring). A profile with no
stored filter row applies no filter and shows every scored cluster — consistent
with :func:`apply_cluster_filters`, which treats a ``None`` filter as a no-op.
A stored filter that no longer validates against ``ClusterFilters`` (enum drift)
raises :class:`InvalidStoredFilterError`, which the router maps to 422, exactly
like the match-filter read path — reading against a silently widened filter
would surface scores the user can no longer express as a filter.
"""

from __future__ import annotations

import uuid
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.models.cluster import JobCluster
from app.models.documents import UserProfile
from app.models.matching import (
    MatchFeedback,
    MatchScore,
    MatchScoringJob,
    MatchScoringJobStatus,
    ProfileMatchFilter,
)
from app.schemas.clusters import ClusterFilters, ClusterPage
from app.schemas.matching import MatchItem, MatchListResponse, MatchStatsResponse
from app.services.clusters import (
    apply_cluster_filters,
    load_source_portals,
    session_dialect,
    to_cluster_summary,
)
from app.services.matching.filter_service import InvalidStoredFilterError
from app.services.matching.ownership import require_owned_profile
from opencareerbazaar_shared.logging import get_logger

log = get_logger("api", "general")

_PENDING_STATUSES = (
    MatchScoringJobStatus.QUEUED.value,
    MatchScoringJobStatus.IN_PROGRESS.value,
)


class MatchQueryService:
    """Read a profile's match scores as page-able, filter-scoped listings."""

    def __init__(self, session: Session, user_id: uuid.UUID) -> None:
        self._s = session
        self._user_id = user_id

    def list_matches(
        self,
        profile_id: uuid.UUID,
        *,
        page: ClusterPage,
        include_dismissed: bool = False,
    ) -> MatchListResponse:
        """Return the profile's scored clusters, filter-scoped and paginated.

        Ordered ``score DESC, scored_at DESC``; ``dismissed`` scores are excluded
        unless *include_dismissed*. Raises :class:`ProfileNotFoundError` for a
        foreign/missing/deleted profile and :class:`InvalidStoredFilterError`
        when the stored filter no longer validates.
        """
        self._require_owned_profile(profile_id)
        filters = self._load_filter(profile_id)

        scoped = self._scored_select(profile_id, filters, include_dismissed)
        total: int = self._s.execute(
            select(func.count()).select_from(scoped.subquery())
        ).scalar_one()

        rows = self._s.execute(
            scoped.order_by(MatchScore.score.desc(), MatchScore.scored_at.desc())
            .options(selectinload(JobCluster.locations))
            .limit(page.limit)
            .offset(page.offset)
        ).all()

        clusters = [cluster for _, cluster in rows]
        portals_by_cluster = load_source_portals(self._s, [c.id for c in clusters])
        items = [
            MatchItem.from_score(
                to_cluster_summary(cluster, portals_by_cluster.get(cluster.id, [])),
                score,
            )
            for score, cluster in rows
        ]

        return MatchListResponse(
            total=total,
            limit=page.limit,
            offset=page.offset,
            threshold=settings.matching_display_threshold,
            items=items,
        )

    def stats(self, profile_id: uuid.UUID) -> MatchStatsResponse:
        """Return counts of scored/pending/failed pairs plus a source breakdown.

        ``pending`` counts queued and in-progress outbox rows; ``failed`` counts
        failed outbox rows; ``by_source`` breaks the persisted scores down by
        their :class:`MatchScoreSource`. Raises :class:`ProfileNotFoundError` for
        a foreign/missing/deleted profile.
        """
        self._require_owned_profile(profile_id)

        scored: int = self._s.execute(
            select(func.count())
            .select_from(MatchScore)
            .where(MatchScore.profile_id == profile_id)
        ).scalar_one()

        status_counts = self._grouped_counts(
            MatchScoringJob.status, MatchScoringJob.profile_id, profile_id
        )
        pending = sum(status_counts.get(s, 0) for s in _PENDING_STATUSES)
        failed = status_counts.get(MatchScoringJobStatus.FAILED.value, 0)

        by_source = self._grouped_counts(
            MatchScore.source, MatchScore.profile_id, profile_id
        )

        return MatchStatsResponse(
            scored=scored,
            pending=pending,
            failed=failed,
            by_source=by_source,
        )

    def _grouped_counts(
        self, key_col: Any, owner_col: Any, profile_id: uuid.UUID
    ) -> dict[str, int]:
        """Count rows grouped by *key_col*, scoped to *profile_id*, str-keyed."""
        counts: dict[str, int] = {}
        for value, count in self._s.execute(
            select(key_col, func.count())
            .where(owner_col == profile_id)
            .group_by(key_col)
        ).all():
            counts[str(value)] = count
        return counts

    def _scored_select(
        self,
        profile_id: uuid.UUID,
        filters: ClusterFilters | None,
        include_dismissed: bool,
    ) -> Any:
        stmt = (
            select(MatchScore, JobCluster)
            .join(JobCluster, JobCluster.id == MatchScore.cluster_id)
            .where(MatchScore.profile_id == profile_id)
        )
        if not include_dismissed:
            stmt = stmt.where(
                or_(
                    MatchScore.feedback.is_(None),
                    MatchScore.feedback != MatchFeedback.DISMISSED,
                )
            )
        return apply_cluster_filters(
            stmt, filters, dialect=session_dialect(self._s)
        )

    def _load_filter(self, profile_id: uuid.UUID) -> ClusterFilters | None:
        row = self._s.scalars(
            select(ProfileMatchFilter).where(
                ProfileMatchFilter.profile_id == profile_id
            )
        ).first()
        if row is None:
            return None
        try:
            return ClusterFilters.model_validate(row.filters)
        except ValidationError as err:
            log.warn(
                "stored match filter no longer validates",
                profile_id=str(profile_id),
            )
            raise InvalidStoredFilterError(
                f"stored match filter for profile {profile_id} is no longer valid"
            ) from err

    def _require_owned_profile(self, profile_id: uuid.UUID) -> UserProfile:
        return require_owned_profile(self._s, self._user_id, profile_id)
