"""add enhancer_jobs outbox table

Revision ID: 0009_enhancer_jobs
Revises: 0008_company_ats_fields
Create Date: 2026-06-22 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009_enhancer_jobs"
down_revision: Union[str, None] = "0008_company_ats_fields"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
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


def downgrade() -> None:
    op.drop_index("ix_enhancer_jobs_status", table_name="enhancer_jobs")
    op.drop_table("enhancer_jobs")
