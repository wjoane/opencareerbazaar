"""ingestion state tables

Revision ID: 0001_ingestion_state
Revises:
Create Date: 2026-05-15 16:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "0001_ingestion_state"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ingestion_portals",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("portal_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_config_hash", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("portal_id", name="uq_ingestion_portals_portal_id"),
    )
    op.create_index(
        "ix_ingestion_portals_portal_id",
        "ingestion_portals",
        ["portal_id"],
        unique=False,
    )

    op.create_table(
        "ingestion_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("portal_uid", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=32), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="running"
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "listings_discovered",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "listings_scraped",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "listings_partial",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column(
            "listings_failed",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["portal_uid"], ["ingestion_portals.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_ingestion_runs_portal_uid", "ingestion_runs", ["portal_uid"], unique=False
    )
    op.create_index(
        "ix_ingestion_runs_portal_started",
        "ingestion_runs",
        ["portal_uid", "started_at"],
        unique=False,
    )

    # ``source_listing_refs`` and ``raw_listing_snapshots`` reference each
    # other (a listing ref points at its latest snapshot, and a snapshot
    # points back at its listing ref). Create the tables with the
    # back-reference FK added afterwards so we don't depend on table
    # creation order.
    op.create_table(
        "source_listing_refs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("portal_uid", sa.Uuid(), nullable=False),
        sa.Column("external_id", sa.String(length=255), nullable=False),
        sa.Column("canonical_url", sa.String(length=2048), nullable=False),
        sa.Column("listing_url", sa.String(length=2048), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="active"
        ),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_scraped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("latest_content_hash", sa.String(length=128), nullable=True),
        sa.Column("latest_snapshot_uid", sa.Uuid(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["portal_uid"], ["ingestion_portals.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "portal_uid",
            "external_id",
            name="uq_source_listing_refs_portal_external",
        ),
        sa.UniqueConstraint(
            "portal_uid",
            "canonical_url",
            name="uq_source_listing_refs_portal_canonical",
        ),
    )
    op.create_index(
        "ix_source_listing_refs_portal_uid",
        "source_listing_refs",
        ["portal_uid"],
        unique=False,
    )
    op.create_index(
        "ix_source_listing_refs_portal_status",
        "source_listing_refs",
        ["portal_uid", "status"],
        unique=False,
    )

    op.create_table(
        "scrape_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("portal_uid", sa.Uuid(), nullable=False),
        sa.Column("source_listing_ref_uid", sa.Uuid(), nullable=False),
        sa.Column("run_uid", sa.Uuid(), nullable=True),
        sa.Column("driver", sa.String(length=32), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="queued"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["portal_uid"], ["ingestion_portals.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_listing_ref_uid"],
            ["source_listing_refs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_uid"], ["ingestion_runs.id"], ondelete="SET NULL"
        ),
        sa.UniqueConstraint(
            "run_uid", "source_listing_ref_uid", name="uq_scrape_jobs_run_listing"
        ),
    )
    op.create_index(
        "ix_scrape_jobs_portal_uid", "scrape_jobs", ["portal_uid"], unique=False
    )
    op.create_index(
        "ix_scrape_jobs_source_listing_ref_uid",
        "scrape_jobs",
        ["source_listing_ref_uid"],
        unique=False,
    )
    op.create_index("ix_scrape_jobs_status", "scrape_jobs", ["status"], unique=False)

    op.create_table(
        "raw_listing_snapshots",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("portal_uid", sa.Uuid(), nullable=False),
        sa.Column("source_listing_ref_uid", sa.Uuid(), nullable=False),
        sa.Column("run_uid", sa.Uuid(), nullable=True),
        sa.Column("scrape_job_uid", sa.Uuid(), nullable=True),
        sa.Column("driver", sa.String(length=32), nullable=False),
        sa.Column("storage_key", sa.String(length=1024), nullable=False),
        sa.Column("content_hash", sa.String(length=128), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column(
            "partial", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_trace", sa.JSON(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["portal_uid"], ["ingestion_portals.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_listing_ref_uid"],
            ["source_listing_refs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["run_uid"], ["ingestion_runs.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["scrape_job_uid"], ["scrape_jobs.id"], ondelete="SET NULL"
        ),
    )
    op.create_index(
        "ix_raw_listing_snapshots_portal_uid",
        "raw_listing_snapshots",
        ["portal_uid"],
        unique=False,
    )
    op.create_index(
        "ix_raw_listing_snapshots_source_listing_ref_uid",
        "raw_listing_snapshots",
        ["source_listing_ref_uid"],
        unique=False,
    )
    op.create_index(
        "ix_raw_listing_snapshots_content_hash",
        "raw_listing_snapshots",
        ["content_hash"],
        unique=False,
    )
    op.create_index(
        "ix_raw_snapshots_listing_fetched",
        "raw_listing_snapshots",
        ["source_listing_ref_uid", "fetched_at"],
        unique=False,
    )

    # Back-reference: source_listing_refs.latest_snapshot_uid -> raw_listing_snapshots.id.
    # Both tables reference each other, so the FK is added *after* both
    # exist. ``batch_alter_table`` falls back to copy-and-move on SQLite
    # (which has no ALTER TABLE ADD CONSTRAINT) and to a plain ALTER on
    # Postgres.
    with op.batch_alter_table("source_listing_refs") as batch_op:
        batch_op.create_foreign_key(
            "fk_source_listing_refs_latest_snapshot",
            "raw_listing_snapshots",
            ["latest_snapshot_uid"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "normalizer_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("portal_uid", sa.Uuid(), nullable=False),
        sa.Column("source_listing_ref_uid", sa.Uuid(), nullable=False),
        sa.Column("raw_snapshot_uid", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="queued"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["portal_uid"], ["ingestion_portals.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_listing_ref_uid"],
            ["source_listing_refs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["raw_snapshot_uid"],
            ["raw_listing_snapshots.id"],
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_normalizer_jobs_portal_uid",
        "normalizer_jobs",
        ["portal_uid"],
        unique=False,
    )
    op.create_index(
        "ix_normalizer_jobs_source_listing_ref_uid",
        "normalizer_jobs",
        ["source_listing_ref_uid"],
        unique=False,
    )
    op.create_index(
        "ix_normalizer_jobs_status", "normalizer_jobs", ["status"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_normalizer_jobs_status", table_name="normalizer_jobs")
    op.drop_index(
        "ix_normalizer_jobs_source_listing_ref_uid", table_name="normalizer_jobs"
    )
    op.drop_index("ix_normalizer_jobs_portal_uid", table_name="normalizer_jobs")
    op.drop_table("normalizer_jobs")

    # Break the snapshot ↔ listing back-reference before dropping snapshots.
    with op.batch_alter_table("source_listing_refs") as batch_op:
        batch_op.drop_constraint(
            "fk_source_listing_refs_latest_snapshot",
            type_="foreignkey",
        )

    op.drop_index(
        "ix_raw_snapshots_listing_fetched", table_name="raw_listing_snapshots"
    )
    op.drop_index(
        "ix_raw_listing_snapshots_content_hash", table_name="raw_listing_snapshots"
    )
    op.drop_index(
        "ix_raw_listing_snapshots_source_listing_ref_uid",
        table_name="raw_listing_snapshots",
    )
    op.drop_index(
        "ix_raw_listing_snapshots_portal_uid", table_name="raw_listing_snapshots"
    )
    op.drop_table("raw_listing_snapshots")

    op.drop_index("ix_scrape_jobs_status", table_name="scrape_jobs")
    op.drop_index(
        "ix_scrape_jobs_source_listing_ref_uid", table_name="scrape_jobs"
    )
    op.drop_index("ix_scrape_jobs_portal_uid", table_name="scrape_jobs")
    op.drop_table("scrape_jobs")

    op.drop_index(
        "ix_source_listing_refs_portal_status", table_name="source_listing_refs"
    )
    op.drop_index(
        "ix_source_listing_refs_portal_uid", table_name="source_listing_refs"
    )
    op.drop_table("source_listing_refs")

    op.drop_index("ix_ingestion_runs_portal_started", table_name="ingestion_runs")
    op.drop_index("ix_ingestion_runs_portal_uid", table_name="ingestion_runs")
    op.drop_table("ingestion_runs")

    op.drop_index("ix_ingestion_portals_portal_id", table_name="ingestion_portals")
    op.drop_table("ingestion_portals")
