"""scrape_jobs.input_ref: drop server default (column must be supplied explicitly)

Revision ID: 0006_drop_input_ref_server_default
Revises: 0005_ingestion_decoupling
Create Date: 2026-05-30
"""

from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "0006_drop_input_ref_srv_default"
down_revision: Union[str, None] = "0005_ingestion_decoupling"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("scrape_jobs") as batch_op:
        batch_op.alter_column(
            "input_ref", server_default=None, existing_type=sa.String(2048), existing_nullable=False
        )


def downgrade() -> None:
    with op.batch_alter_table("scrape_jobs") as batch_op:
        batch_op.alter_column(
            "input_ref", server_default="", existing_type=sa.String(2048), existing_nullable=False
        )
