"""ingestion decoupling: scrape_jobs queue columns, portal rate gate, run enqueued count

Revision ID: 0005_ingestion_decoupling
Revises: 0004_add_portal_icon
Create Date: 2026-05-30
"""
from __future__ import annotations

from typing import Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_ingestion_decoupling"
down_revision: Union[str, None] = "0004_add_portal_icon"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "scrape_jobs",
        sa.Column("kind", sa.String(16), nullable=False, server_default="remote"),
    )
    op.add_column(
        "scrape_jobs",
        sa.Column("input_ref", sa.String(2048), nullable=False, server_default=""),
    )
    op.add_column(
        "scrape_jobs",
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.add_column(
        "scrape_jobs",
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
    )
    op.add_column(
        "scrape_jobs",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("scrape_jobs", sa.Column("locked_by", sa.String(128), nullable=True))
    op.add_column(
        "scrape_jobs", sa.Column("source_page_url", sa.String(2048), nullable=True)
    )
    op.create_index(
        "ix_scrape_jobs_dispatch", "scrape_jobs", ["status", "available_at"]
    )
    op.create_index(
        "uq_scrape_jobs_open_per_listing",
        "scrape_jobs",
        ["source_listing_ref_uid"],
        unique=True,
        sqlite_where=sa.text("status IN ('queued', 'in_progress')"),
        postgresql_where=sa.text("status IN ('queued', 'in_progress')"),
    )

    op.add_column(
        "ingestion_portals",
        sa.Column("next_remote_release_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "ingestion_runs",
        sa.Column(
            "listings_enqueued", sa.Integer(), nullable=False, server_default="0"
        ),
    )


def downgrade() -> None:
    op.drop_column("ingestion_runs", "listings_enqueued")
    op.drop_column("ingestion_portals", "next_remote_release_at")
    op.drop_index("uq_scrape_jobs_open_per_listing", table_name="scrape_jobs")
    op.drop_index("ix_scrape_jobs_dispatch", table_name="scrape_jobs")
    for col in (
        "source_page_url", "locked_by", "lease_expires_at",
        "max_attempts", "available_at", "input_ref", "kind",
    ):
        op.drop_column("scrape_jobs", col)
