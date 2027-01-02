"""add icon_filename to ingestion_portals

Revision ID: 0004_add_portal_icon
Revises: 0003_dedup_schema
Create Date: 2026-05-28 10:00:00.000000

"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_add_portal_icon"
down_revision: Union[str, None] = "0003_dedup_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ingestion_portals",
        sa.Column("icon_filename", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ingestion_portals", "icon_filename")
