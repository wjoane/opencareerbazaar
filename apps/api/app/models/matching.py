"""SQLAlchemy models for the matching feature (M26/M27).

A profile has at most one match filter: the ``profile_id`` foreign key is
``UNIQUE``, so the write path upserts rather than accumulating rows. The
``filters`` column stores a ``ClusterFilters`` document
(``app.schemas.clusters``) serialized with ``model_dump(mode="json")`` — the
JSONB is always a valid, re-parsable filter. Deleting the parent profile
cascades the filter row.

Scoring persistence (M27) lives here too: ``match_scores`` holds the one score
per ``(profile_id, cluster_id)`` pair, ``match_scoring_jobs`` is the scoring
outbox (plain-text status like the other outboxes), and ``match_dispatch_state``
is the singleton watermark row driving continuous dispatch. Statuses on domain
tables use native PG enums (project convention for controlled vocabularies);
the outbox status stays plain text, matching the sibling ``enhancer_jobs`` /
``normalizer_jobs`` outboxes.

``JSONB`` on PostgreSQL degrades to ``JSON`` on the sqlite test schema via the
same ``with_variant`` pattern used by ``profile_versions.data``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._utils import _pg_enum_owned, _utcnow


class MatchScoreSource(StrEnum):
    """Origin of a persisted match score."""

    LLM = "llm"
    MODEL = "model"
    FEEDBACK = "feedback"


class MatchFeedback(StrEnum):
    """User feedback recorded against a match score."""

    UP = "up"
    DOWN = "down"
    DISMISSED = "dismissed"


class MatchScoringJobStatus(StrEnum):
    """Lifecycle states for a :class:`MatchScoringJob` outbox row.

    Stored as plain text (the column is ``String(32)``) so it stays consistent
    with the sibling ``enhancer_jobs`` / ``normalizer_jobs`` outboxes; the enum
    exists to keep the values typo-proof at the call sites that read/write them.
    """

    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"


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


class MatchScore(Base):
    """The persisted fit score for one ``(profile, cluster)`` pair.

    At most one row per pair (``profile_id, cluster_id`` is ``UNIQUE``); the
    scoring worker upserts. ``score`` is a ``NUMERIC(4,3)`` in ``[0, 1]``, the
    weighted overall computed from the optional ``subscores``. ``feedback`` is
    user-supplied and is never overwritten by re-scoring. Deleting the parent
    profile or cluster cascades the row.
    """

    __tablename__ = "match_scores"
    __table_args__ = (
        UniqueConstraint(
            "profile_id", "cluster_id", name="uq_match_scores_profile_cluster"
        ),
        CheckConstraint(
            "score >= 0 AND score <= 1", name="ck_match_scores_score_range"
        ),
        Index(
            "ix_match_scores_profile_score", "profile_id", text("score DESC")
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    cluster_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_clusters.id", ondelete="CASCADE"),
        nullable=False,
    )
    score: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    subscores: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB().with_variant(JSON, "sqlite"), nullable=True
    )
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[MatchScoreSource] = mapped_column(
        _pg_enum_owned(MatchScoreSource, "match_score_source_enum"),
        nullable=False,
    )
    prompt_key: Mapped[str | None] = mapped_column(String, nullable=True)
    prompt_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    feedback: Mapped[MatchFeedback | None] = mapped_column(
        _pg_enum_owned(MatchFeedback, "match_feedback_enum"), nullable=True
    )
    feedback_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    scored_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class MatchScoringJob(Base):
    """Outbox row queued for the LLM scoring worker (M27).

    One row per ``(profile, cluster)`` pair (``UNIQUE``). Keyed like the
    sibling outboxes with a plain-text ``status`` and an ``attempts`` counter;
    consumed by the ``score_match`` task and redriven by the outbox drain.
    """

    __tablename__ = "match_scoring_jobs"
    __table_args__ = (
        UniqueConstraint(
            "profile_id", "cluster_id", name="uq_match_scoring_jobs_profile_cluster"
        ),
        Index("ix_match_scoring_jobs_status", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        nullable=False,
    )
    cluster_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_clusters.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=MatchScoringJobStatus.QUEUED
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    enqueued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class MatchDispatchState(Base):
    """Singleton watermark row driving continuous match-scoring dispatch (M27).

    Exactly one row (``id = 1``, enforced by a CHECK constraint). The
    ``enhancer_watermark`` records the newest ``enhancer_jobs.completed_at``
    already dispatched, so each tick only considers clusters enhanced since.
    """

    __tablename__ = "match_dispatch_state"
    __table_args__ = (
        CheckConstraint("id = 1", name="ck_match_dispatch_state_singleton"),
    )

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    enhancer_watermark: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
