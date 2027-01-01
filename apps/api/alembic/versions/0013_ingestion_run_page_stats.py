"""add pages_crawled and page_stats to ingestion_runs

Revision ID: 0013_ingestion_run_page_stats
Revises: 0012_users_resumes_profiles
Create Date: 2026-07-07 12:00:00.000000

"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013_ingestion_run_page_stats"
down_revision: Union[str, None] = "0012_users_resumes_profiles"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ingestion_runs",
        sa.Column("pages_crawled", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "ingestion_runs",
        sa.Column("page_stats", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ingestion_runs", "page_stats")
    op.drop_column("ingestion_runs", "pages_crawled")
