"""SQLAlchemy model for persisted, per-profile match filters (M26).

A profile has at most one match filter: the ``profile_id`` foreign key is
``UNIQUE``, so the write path upserts rather than accumulating rows. The
``filters`` column stores a ``ClusterFilters`` document
(``app.schemas.clusters``) serialized with ``model_dump(mode="json")`` — the
JSONB is always a valid, re-parsable filter. Deleting the parent profile
cascades the filter row.

``JSONB`` on PostgreSQL degrades to ``JSON`` on the sqlite test schema via the
same ``with_variant`` pattern used by ``profile_versions.data``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._utils import _utcnow


class ProfileMatchFilter(Base):
    __tablename__ = "profile_match_filters"
    __table_args__ = (
        UniqueConstraint("profile_id", name="uq_profile_match_filters_profile_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    filters: Mapped[dict[str, Any]] = mapped_column(
        JSONB().with_variant(JSON, "sqlite"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
