"""ATS board tracking on scrape_jobs and companies (M33)

- ``scrape_jobs.ats_slug`` (``VARCHAR(255)`` NULL): the company board a job was
  discovered on. One ATS portal serves many boards, so the portal alone does not
  tell which company a listing belongs to. NULL for non-ATS portals.
- ``companies.ats_verified_at`` (``TIMESTAMPTZ`` NULL): when the registered board
  last returned jobs. Aggregator copies are skipped only for verified boards, so
  an empty or closed board never costs a job. NULL until the first discovery run
  finds jobs on the board.

Downgrade drops both columns.

Revision ID: 0020_ats_board_tracking
Revises: 0019_matching_drift
Create Date: 2026-12-31 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0020_ats_board_tracking"
down_revision: Union[str, None] = "0019_matching_drift"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("scrape_jobs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("ats_slug", sa.String(length=255), nullable=True))
    with op.batch_alter_table("companies", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("ats_verified_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("companies", schema=None) as batch_op:
        batch_op.drop_column("ats_verified_at")
    with op.batch_alter_table("scrape_jobs", schema=None) as batch_op:
        batch_op.drop_column("ats_slug")
