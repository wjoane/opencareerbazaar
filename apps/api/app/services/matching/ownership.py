"""Shared ownership guard for the profile-scoped matching services.

Every matching service (filter, query, feedback) operates on a profile that
must belong to the calling user and not be soft-deleted. The guard lives here
once; each service passes its own not-found exception type so its established
error contract (``MatchFilterNotFoundError`` vs ``ProfileNotFoundError``, both
mapped to 404 at the router) is preserved.
"""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.documents import UserProfile


class ProfileNotFoundError(LookupError):
    """The profile is not owned by the requesting user, or is deleted/missing."""


def require_owned_profile(
    session: Session,
    user_id: uuid.UUID,
    profile_id: uuid.UUID,
    *,
    not_found: type[Exception] = ProfileNotFoundError,
) -> UserProfile:
    """Return the profile iff it is owned by *user_id* and not soft-deleted.

    Raises *not_found* (default :class:`ProfileNotFoundError`) otherwise.
    """
    owned = session.scalars(
        select(UserProfile).where(
            UserProfile.id == profile_id,
            UserProfile.user_id == user_id,
            UserProfile.deleted_at.is_(None),
        )
    ).first()
    if owned is None:
        raise not_found(f"profile {profile_id} not found")
    return owned
