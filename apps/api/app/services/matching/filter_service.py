"""MatchFilterService: one persisted, validated match filter per profile.

Every operation is ownership-scoped: the target profile must belong to the
service's ``user_id`` and not be soft-deleted, mirroring
:class:`app.services.documents.service.ProfileService`. The stored ``filters``
column is always a valid ``ClusterFilters`` document — ``put`` serializes a
validated model with ``model_dump(mode="json", exclude_none=True)`` and ``get``
re-parses strictly, so enum drift on read surfaces as an explicit error the
router maps to 422 rather than silently widening the filter (spec §11).
"""

from __future__ import annotations

import uuid
from typing import Any, Callable

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.documents import ProfileStatus, UserProfile
from app.models.matching import ProfileMatchFilter
from app.schemas.clusters import ClusterFilters
from jobfitengine_shared.logging import get_logger

log = get_logger("api", "general")

EnqueueBackfill = Callable[[uuid.UUID], Any]


def _noop_backfill(_profile_id: uuid.UUID) -> None:
    """Default enqueue: do nothing (used when no dispatcher is wired in)."""


class MatchFilterNotFoundError(LookupError):
    """The profile is not owned/deleted, or it has no stored match filter."""


class InvalidStoredFilterError(RuntimeError):
    """A stored filter no longer validates against ``ClusterFilters``.

    Raised on read when enum drift (a removed value) invalidates the persisted
    document. The router maps this to 422 so the user re-saves their filter,
    rather than scoring against a silently widened filter.
    """


class MatchFilterService:
    def __init__(
        self,
        session: Session,
        user_id: uuid.UUID,
        *,
        enqueue_backfill: EnqueueBackfill = _noop_backfill,
    ) -> None:
        self._session = session
        self._user_id = user_id
        self._enqueue_backfill = enqueue_backfill

    def get(self, profile_id: uuid.UUID) -> tuple[ProfileMatchFilter, ClusterFilters]:
        """Return the stored filter row and its strictly re-parsed document.

        Raises ``MatchFilterNotFoundError`` when the profile is not owned or has
        no filter, and ``InvalidStoredFilterError`` when the stored JSONB no
        longer validates against ``ClusterFilters``.
        """
        self._require_owned_profile(profile_id)
        row = self._filter_for(profile_id)
        if row is None:
            raise MatchFilterNotFoundError(
                f"profile {profile_id} has no match filter"
            )
        try:
            filters = ClusterFilters.model_validate(row.filters)
        except ValidationError as err:
            log.warn("stored match filter no longer validates", profile_id=str(profile_id))
            raise InvalidStoredFilterError(
                f"stored match filter for profile {profile_id} is no longer valid"
            ) from err
        return row, filters

    def put(
        self, profile_id: uuid.UUID, filters: ClusterFilters
    ) -> tuple[ProfileMatchFilter, ClusterFilters]:
        """Upsert the profile's match filter, replacing any existing row.

        Stores ``filters.model_dump(mode="json", exclude_none=True)`` so the
        persisted JSONB is always a valid ``ClusterFilters`` document. Raises
        ``MatchFilterNotFoundError`` when the profile is not owned.

        When the target profile is ``FINALIZED``, the injected
        ``enqueue_backfill`` is invoked *after* the filter is committed
        (persist-then-publish) so the newest matching clusters are scored against
        the just-saved filter. Non-finalized profiles never trigger scoring.
        """
        profile = self._require_owned_profile(profile_id)
        payload = filters.model_dump(mode="json", exclude_none=True)
        row = self._filter_for(profile_id)
        if row is None:
            row = ProfileMatchFilter(profile_id=profile_id, filters=payload)
            self._session.add(row)
        else:
            row.filters = payload
        self._session.commit()
        self._session.refresh(row)
        log.info("match filter saved", profile_id=str(profile_id))
        if profile.status == ProfileStatus.FINALIZED:
            self._enqueue_backfill(profile_id)
        return row, filters

    def delete(self, profile_id: uuid.UUID) -> None:
        """Delete the profile's match filter if present (idempotent).

        Raises ``MatchFilterNotFoundError`` only when the profile is not owned;
        deleting an owned profile that has no filter is a no-op.
        """
        self._require_owned_profile(profile_id)
        row = self._filter_for(profile_id)
        if row is not None:
            self._session.delete(row)
            self._session.commit()
            log.info("match filter deleted", profile_id=str(profile_id))

    def _require_owned_profile(self, profile_id: uuid.UUID) -> UserProfile:
        owned = self._session.scalars(
            select(UserProfile).where(
                UserProfile.id == profile_id,
                UserProfile.user_id == self._user_id,
                UserProfile.deleted_at.is_(None),
            )
        ).first()
        if owned is None:
            raise MatchFilterNotFoundError(f"profile {profile_id} not found")
        return owned

    def _filter_for(self, profile_id: uuid.UUID) -> ProfileMatchFilter | None:
        return self._session.scalars(
            select(ProfileMatchFilter).where(
                ProfileMatchFilter.profile_id == profile_id
            )
        ).first()
