"""users, resumes, user_profiles, profile_versions, profile_sources (M23)

Adds ownership + resume/profile storage for resume upload and profile
extraction. Auth does not exist yet: a single default local user is seeded
and all API operations attach to it, so enabling auth later is an
authentication-layer change, not a schema change.

Revision ID: 0012_users_resumes_profiles
Revises: 0011_cluster_enhancer_jobs
Create Date: 2026-07-04 00:00:00.000000

"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0012_users_resumes_profiles"
down_revision: Union[str, None] = "0011_cluster_enhancer_jobs"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

DEFAULT_USER_ID = "00000000-0000-0000-0000-000000000001"

resume_parse_status = sa.Enum(
    "uploaded", "parsed", "parse_failed", name="resume_parse_status_enum"
)
profile_status = sa.Enum(
    "empty", "extracting", "extraction_failed", "ready", name="profile_status_enum"
)
profile_version_source = sa.Enum(
    "extraction", "manual_edit", name="profile_version_source_enum"
)


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("display_name", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )
    op.create_table(
        "resumes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=100), nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=False),
        sa.Column("storage_key", sa.String(length=500), nullable=False),
        sa.Column("parsed_text", sa.Text(), nullable=True),
        sa.Column(
            "parse_status", resume_parse_status, nullable=False, server_default="uploaded"
        ),
        sa.Column("parse_error", sa.String(length=200), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_resumes_user_id", "resumes", ["user_id"])
    op.create_table(
        "user_profiles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("status", profile_status, nullable=False, server_default="empty"),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_user_profiles_user_id", "user_profiles", ["user_id"])
    op.create_table(
        "profile_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "data", postgresql.JSONB().with_variant(sa.JSON(), "sqlite"), nullable=False
        ),
        sa.Column("source", profile_version_source, nullable=False),
        sa.Column("source_resume_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["profile_id"], ["user_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_resume_id"], ["resumes.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "profile_id", "version", name="uq_profile_versions_profile_version"
        ),
    )
    op.create_table(
        "profile_sources",
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("resume_id", sa.Uuid(), nullable=False),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("profile_id", "resume_id"),
        sa.ForeignKeyConstraint(["profile_id"], ["user_profiles.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["resume_id"], ["resumes.id"], ondelete="CASCADE"),
    )
    users_table = sa.table(
        "users",
        sa.column("id", sa.Uuid()),
        sa.column("email", sa.String()),
        sa.column("display_name", sa.String()),
        sa.column("created_at", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    seeded_at = datetime.now(tz=timezone.utc)
    op.bulk_insert(
        users_table,
        [
            {
                "id": uuid.UUID(DEFAULT_USER_ID),
                "email": "local@opencareerbazaar.local",
                "display_name": "Local User",
                "created_at": seeded_at,
                "updated_at": seeded_at,
            }
        ],
    )


def downgrade() -> None:
    op.drop_table("profile_sources")
    op.drop_table("profile_versions")
    op.drop_index("ix_user_profiles_user_id", table_name="user_profiles")
    op.drop_table("user_profiles")
    op.drop_index("ix_resumes_user_id", table_name="resumes")
    op.drop_table("resumes")
    op.drop_table("users")
    profile_version_source.drop(op.get_bind(), checkfirst=True)
    profile_status.drop(op.get_bind(), checkfirst=True)
    resume_parse_status.drop(op.get_bind(), checkfirst=True)
