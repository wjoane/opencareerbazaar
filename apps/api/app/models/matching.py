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


class MatchModelStatus(StrEnum):
    """Lifecycle states for a :class:`MatchModel` registry row.

    A profile has at most one ``ACTIVE`` model at a time (enforced by a partial
    unique index). ``CANDIDATE`` rows are freshly trained and awaiting the
    quality gate, ``REJECTED`` lost the gate or failed training, and ``RETIRED``
    was superseded by a newer active model.
    """

    CANDIDATE = "candidate"
    ACTIVE = "active"
    REJECTED = "rejected"
    RETIRED = "retired"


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
    user-supplied and is never overwritten by re-scoring. ``model_version_id``
    is the provenance discriminator: set when a :class:`MatchModel` produced the
    score (NULL for LLM-scored rows) and reset to NULL if that model row is
    deleted. Deleting the parent profile or cluster cascades the row.

    Drift bookkeeping (M30-T1): ``model_predicted`` is what the active model
    predicted for the pair at label time — captured from the row's own model
    score when a label (LLM or feedback) overwrites a model-scored row, and NULL
    when no model prediction was available. ``label_updated_at`` stamps when the
    row last became a training label; the model path is not a label, so it never
    sets it. Together they let the drift check measure label-vs-prediction
    divergence without reloading a model artifact.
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
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("match_models.id", ondelete="SET NULL"),
        nullable=True,
    )
    model_predicted: Mapped[Decimal | None] = mapped_column(
        Numeric(4, 3), nullable=True
    )
    label_updated_at: Mapped[datetime | None] = mapped_column(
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


class MatchTrickleState(Base):
    """Per-profile bookkeeping for the daily LLM trickle (M30).

    One row per profile (``profile_id`` is the PK). ``last_run_at`` records when
    the trickle last dispatched re-label jobs for the profile, gating the 24h
    window in the M30-T3 maintenance beat. Deleting the parent profile cascades
    the row. This task only adds the table; the trickle logic lands in M30-T3.
    """

    __tablename__ = "match_trickle_state"

    profile_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("user_profiles.id", ondelete="CASCADE"),
        primary_key=True,
    )
    last_run_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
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


class MatchModel(Base):
    """App-side registry row for a per-profile match-scoring model (M29).

    Points at the trained artifact in MLflow (``mlflow_run_id`` /
    ``mlflow_model_uri`` are NULL while training is in flight) and records the
    holdout metrics and label counts behind the quality gate. A profile has at
    most one ``ACTIVE`` model at any time, enforced by the partial unique index
    ``uq_match_models_active_per_profile`` — multiple ``CANDIDATE`` /
    ``REJECTED`` / ``RETIRED`` rows per profile are allowed. Deleting the parent
    profile cascades its model rows; ``match_scores.model_version_id`` is set
    NULL when a referenced model row is deleted.

    ``label_count`` / ``feedback_label_count`` default to ``0`` so the training
    task can insert a bare ``CANDIDATE`` row before the label set is assembled.
    """

    __tablename__ = "match_models"
    __table_args__ = (
        Index(
            "uq_match_models_active_per_profile",
            "profile_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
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
    status: Mapped[MatchModelStatus] = mapped_column(
        _pg_enum_owned(MatchModelStatus, "match_model_status_enum"),
        nullable=False,
    )
    feature_extractor: Mapped[str] = mapped_column(String, nullable=False)
    mlflow_run_id: Mapped[str | None] = mapped_column(String, nullable=True)
    mlflow_model_uri: Mapped[str | None] = mapped_column(String, nullable=True)
    label_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    feedback_label_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default=text("0")
    )
    holdout_mae: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    holdout_r2: Mapped[Decimal | None] = mapped_column(Numeric, nullable=True)
    trained_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    activated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )
