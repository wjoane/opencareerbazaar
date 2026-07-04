"""rekey enhancer_jobs onto job_clusters (M21 pipeline reorder)

Enhancement moves after deduplication and operates on merged clusters, so
the outbox is dropped and recreated keyed on ``job_clusters.id`` instead of
``job_versions.id``. In-flight version-keyed rows are discarded: their
versions have either already reached a cluster (which gets its own row from
the dedup service) or will on the next normalization pass. ``job_clusters``
gains ``enhanced_at`` / ``enhancer_version`` bookkeeping columns.

Revision ID: 0011_cluster_enhancer_jobs
Revises: 0010_ingestion_run_resume_state
Create Date: 2026-07-03 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_cluster_enhancer_jobs"
down_revision: Union[str, None] = "0010_ingestion_run_resume_state"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_index("ix_enhancer_jobs_status", table_name="enhancer_jobs")
    op.drop_table("enhancer_jobs")
    op.create_table(
        "enhancer_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("cluster_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="queued"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["cluster_id"], ["job_clusters.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("cluster_id", name="uq_enhancer_jobs_cluster_id"),
    )
    op.create_index("ix_enhancer_jobs_status", "enhancer_jobs", ["status"])
    op.add_column(
        "job_clusters",
        sa.Column("enhanced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "job_clusters",
        sa.Column("enhancer_version", sa.String(length=32), nullable=True),
    )
    op.add_column(
        "job_clusters",
        sa.Column(
            "enhancement_metadata",
            postgresql.JSONB().with_variant(sa.JSON(), "sqlite"),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("job_clusters", "enhancement_metadata")
    op.drop_column("job_clusters", "enhancer_version")
    op.drop_column("job_clusters", "enhanced_at")
    op.drop_index("ix_enhancer_jobs_status", table_name="enhancer_jobs")
    op.drop_table("enhancer_jobs")
    op.create_table(
        "enhancer_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("job_version_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="queued"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["job_version_id"], ["job_versions.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint("job_version_id", name="uq_enhancer_jobs_job_version_id"),
    )
    op.create_index("ix_enhancer_jobs_status", "enhancer_jobs", ["status"])
