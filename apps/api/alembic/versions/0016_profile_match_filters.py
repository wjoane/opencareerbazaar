"""profile_match_filters: one persisted, validated match filter per profile (M26)

Adds the ``profile_match_filters`` table backing the match-filter endpoints.
Each profile has at most one filter (``profile_id`` is ``UNIQUE``); the
``filters`` column stores a serialized ``ClusterFilters`` document. ``JSONB`` on
PostgreSQL degrades to ``JSON`` on the sqlite test schema, matching
``profile_versions.data``. Deleting the parent profile cascades the row.

Downgrade drops the table.

Revision ID: 0016_profile_match_filters
Revises: 0015_profile_finalization
Create Date: 2026-07-12 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016_profile_match_filters"
down_revision: Union[str, None] = "0015_profile_finalization"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "profile_match_filters",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column(
            "filters",
            postgresql.JSONB().with_variant(sa.JSON(), "sqlite"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["user_profiles.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "profile_id", name="uq_profile_match_filters_profile_id"
        ),
    )


def downgrade() -> None:
    op.drop_table("profile_match_filters")
