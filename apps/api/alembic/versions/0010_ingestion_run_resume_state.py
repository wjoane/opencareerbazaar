"""add resume_state to ingestion_runs

Revision ID: 0010_ingestion_run_resume_state
Revises: 0009_enhancer_jobs
Create Date: 2026-07-01 12:00:00.000000

"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010_ingestion_run_resume_state"
down_revision: Union[str, None] = "0009_enhancer_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ingestion_runs",
        sa.Column("resume_state", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ingestion_runs", "resume_state")
