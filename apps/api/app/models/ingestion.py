"""SQLAlchemy models for ingestion state.

These tables live outside the canonical job schema. They track:

* registered portals and their last validated config hash
  (``ingestion_portals``);
* run lifecycle for full / incremental / rescrape scans
  (``ingestion_runs``);
* one row per portal + canonical listing identity, including
  active-status state machine for "still present? gone?"
  (``source_listing_refs``);
* idempotent per-run scrape work units with retry state
  (``scrape_jobs``);
* the raw artifact pointers (``raw_listing_snapshots``); and
* outbox-style work for the downstream normalizer service
  (``normalizer_jobs``).

The package-level ``IngestionPipeline`` does not depend on any of these
— they are the operational state Celery tasks (iteration 10) read and
write while orchestrating the pipeline. Keeping them isolated under
``app.models`` (not ``packages/ingestion``) preserves the boundary:
the reusable package never imports SQLAlchemy.

UUID primary keys (per ``AGENTS.md``) use SQLAlchemy 2's portable
``Uuid`` type so the same models run on Postgres (native ``UUID``)
and on SQLite (CHAR(32)) in unit tests.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class IngestionPortal(Base):
    """A portal as known to the ingestion subsystem.

    ``portal_id`` is the slug from ``portals.yml`` (e.g. ``"lever-palantir"``).
    ``last_config_hash`` lets the scheduler decide whether the validated
    config has changed since the last run without re-validating every tick.
    """

    __tablename__ = "ingestion_portals"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    portal_id: Mapped[str] = mapped_column(
        String(64), unique=True, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    icon_filename: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_config_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    next_remote_release_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    runs: Mapped[list[IngestionRun]] = relationship(
        back_populates="portal", cascade="all, delete-orphan"
    )
    listings: Mapped[list[SourceListingRef]] = relationship(
        back_populates="portal", cascade="all, delete-orphan"
    )


class IngestionRun(Base):
    """One full / incremental / rescrape run.

    Tracks counts produced by ``IngestionPipeline.PipelineResult`` plus
    a status state machine: ``running -> completed`` on success,
    ``running -> failed`` on uncaught error. ``error`` is free-form text
    truncated by the caller.
    """

    __tablename__ = "ingestion_runs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    portal_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ingestion_portals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    mode: Mapped[str] = mapped_column(String(32), nullable=False)  # full|incremental|rescrape
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="running"
    )  # running|completed|failed
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    listings_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    listings_scraped: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    listings_partial: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    listings_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    listings_enqueued: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resume_state: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    portal: Mapped[IngestionPortal] = relationship(back_populates="runs")

    __table_args__ = (
        Index("ix_ingestion_runs_portal_started", "portal_uid", "started_at"),
    )


class SourceListingRef(Base):
    """One row per portal + canonical listing.

    Acts as the *durable* identity of a listing across runs: the
    deduplication key plus the lifecycle state machine
    (``active -> possibly_inactive -> inactive``) is what makes
    rescrape and "listing disappeared" detection idempotent.
    """

    __tablename__ = "source_listing_refs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    portal_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ingestion_portals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    listing_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="active"
    )  # active|possibly_inactive|inactive
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_scraped_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    latest_content_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    latest_snapshot_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("raw_listing_snapshots.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )

    portal: Mapped[IngestionPortal] = relationship(back_populates="listings")
    latest_snapshot: Mapped[RawListingSnapshot | None] = relationship(
        foreign_keys=[latest_snapshot_uid], post_update=True
    )

    __table_args__ = (
        UniqueConstraint(
            "portal_uid", "external_id", name="uq_source_listing_refs_portal_external"
        ),
        UniqueConstraint(
            "portal_uid", "canonical_url", name="uq_source_listing_refs_portal_canonical"
        ),
        Index("ix_source_listing_refs_portal_status", "portal_uid", "status"),
    )


class ScrapeJob(Base):
    """One idempotent scrape work item.

    The unique constraint on ``(run_uid, source_listing_ref_uid)``
    enforces "one scrape attempt per listing per run". Retries bump
    ``attempts`` rather than creating new rows so the queue cannot
    explode when transient failures stack up.
    """

    __tablename__ = "scrape_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    portal_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ingestion_portals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_listing_ref_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("source_listing_refs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ingestion_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    driver: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="queued"
    )  # queued|in_progress|completed|failed|skipped
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    scheduled_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="remote")
    input_ref: Mapped[str] = mapped_column(String(2048), nullable=False)
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    locked_by: Mapped[str | None] = mapped_column(String(128), nullable=True)
    source_page_url: Mapped[str | None] = mapped_column(String(2048), nullable=True)

    __table_args__ = (
        UniqueConstraint(
            "run_uid", "source_listing_ref_uid", name="uq_scrape_jobs_run_listing"
        ),
        Index("ix_scrape_jobs_status", "status"),
        Index("ix_scrape_jobs_dispatch", "status", "available_at"),
        Index(
            "uq_scrape_jobs_open_per_listing",
            "source_listing_ref_uid",
            unique=True,
            sqlite_where=text("status IN ('queued', 'in_progress')"),
            postgresql_where=text("status IN ('queued', 'in_progress')"),
        ),
    )


class RawListingSnapshot(Base):
    """Pointer to one raw artifact written by an artifact store.

    The artifact bytes live in S3 / MinIO (or filesystem) at
    ``storage_key``. Postgres stores only the metadata + content hash,
    so a hash comparison can short-circuit rescrape without re-fetching
    the object.
    """

    __tablename__ = "raw_listing_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    portal_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ingestion_portals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_listing_ref_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("source_listing_refs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    run_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ingestion_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    scrape_job_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("scrape_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    driver: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(1024), nullable=False)
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    partial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    source_trace: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)

    __table_args__ = (
        Index(
            "ix_raw_snapshots_listing_fetched", "source_listing_ref_uid", "fetched_at"
        ),
    )


class NormalizerJob(Base):
    """Outbox row queued for the downstream normalizer service.

    A new row is created the first time a listing is scraped and again
    whenever the content hash changes on rescrape. The normalizer
    consumes these in order and clears its own retry state via
    ``status`` / ``attempts``. ``status='skipped'`` means ATS detection
    determined a templated ATS board owns the listing, so normalization
    was deliberately not performed (no job version produced).
    """

    __tablename__ = "normalizer_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    portal_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ingestion_portals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    source_listing_ref_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("source_listing_refs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_snapshot_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("raw_listing_snapshots.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="queued"
    )  # queued|in_progress|completed|failed|skipped
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    __table_args__ = (
        Index("ix_normalizer_jobs_status", "status"),
    )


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
    """Outbox row queued for the post-normalization LLM enhancement stage.

    Created when a new job version is persisted; consumed by the
    ``enhance_version`` task, which gap-fills missing canonical fields with a
    single LLM call and then creates the downstream ``DedupJob``. This makes the
    outbox chain ``normalizer_jobs -> enhancer_jobs -> dedup_jobs``.
    """

    __tablename__ = "enhancer_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_versions.id", ondelete="CASCADE"),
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
