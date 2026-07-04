"""SQLAlchemy 2 model for the post-deduplication enhancement outbox.

Owned by the enhancement stage (M21): one row per job cluster, created or
reset by the deduplication service whenever it (re)merges a cluster
snapshot, consumed by the ``enhance_cluster`` task. This makes the outbox
chain ``normalizer_jobs -> dedup_jobs -> enhancer_jobs``.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models._utils import _utcnow


class EnhancerJobStatus(StrEnum):
    """Lifecycle states for an :class:`EnhancerJob` outbox row.

    Stored as plain text (the column is ``String(32)``) so it stays consistent
    with the sibling ``normalizer_jobs`` outbox; the enum exists to keep the
    values typo-proof at the call sites that read/write them.
    """

    QUEUED = "queued"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"


class EnhancerJob(Base):
    """Outbox row queued for the post-deduplication LLM enhancement stage.

    Keyed on the cluster, not a job version: enhancement gap-fills the merged
    cluster record, and re-runs whenever deduplication refreshes the snapshot
    (the pipeline skips the LLM call when no whitelisted field is empty).
    """

    __tablename__ = "enhancer_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cluster_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_clusters.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=EnhancerJobStatus.QUEUED
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    enqueued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_enhancer_jobs_status", "status"),
    )
