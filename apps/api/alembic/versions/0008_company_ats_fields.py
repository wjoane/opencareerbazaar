"""add ats_portal and ats_slug to companies

Revision ID: 0008_company_ats_fields
Revises: 0007_company_match_keys
Create Date: 2026-06-21 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_company_ats_fields"
down_revision: Union[str, None] = "0007_company_match_keys"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("ats_portal", sa.String(length=64), nullable=True))
    op.add_column("companies", sa.Column("ats_slug", sa.String(length=255), nullable=True))
    op.create_index(
        "ix_companies_ats_portal_slug", "companies", ["ats_portal", "ats_slug"]
    )


def downgrade() -> None:
    op.drop_index("ix_companies_ats_portal_slug", table_name="companies")
    op.drop_column("companies", "ats_slug")
    op.drop_column("companies", "ats_portal")
