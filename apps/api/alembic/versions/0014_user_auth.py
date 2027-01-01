"""users: add password_hash and role; create user_sessions (M25)

Adds authentication and role-based authorization to the users table:
- password_hash: Argon2id PHC string (NOT NULL, no server default)
- role: native PG enum (user|admin), NOT NULL, default 'user'

Creates a new user_sessions table for server-side session storage:
- token_hash: SHA-256 hex of the opaque token (unique, no raw token stored)
- created_at, expires_at: UTC timestamps for rolling 14-day expiry

Deletes the stub user (DEFAULT_USER_ID) to free the migration from
needing a default password_hash; ForeignKey CASCADE cascades to resumes,
profiles, profile_versions, and profile_sources.

Raw resume files in object storage are intentionally left orphaned
(dev-only data; no cleanup needed in production).

Revision ID: 0014_user_auth
Revises: 0013_ingestion_run_page_stats
Create Date: 2026-07-07 00:00:00.000000

"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0014_user_auth"
down_revision: Union[str, None] = "0013_ingestion_run_page_stats"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# UUID without hyphens for database compatibility (SQLite stores UUIDs as strings without hyphens).
DEFAULT_USER_ID = "00000000000000000000000000000001"

user_role_enum = sa.Enum("user", "admin", name="user_role_enum")


def upgrade() -> None:
    # Step 1: Delete stub user (cascades to resumes, profiles, versions, sources).
    op.execute(
        f"DELETE FROM users WHERE id = '{DEFAULT_USER_ID}'"
    )

    # Step 2: Create enum and add columns to users.
    user_role_enum.create(op.get_bind())
    # For SQLite compatibility: add password_hash with a temporary server_default.
    # PostgreSQL: server_default is not set (handled by NOT NULL constraint).
    # The server_default is migration-only; no production code relies on it.
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        # SQLite requires server_default for NOT NULL columns.
        op.add_column(
            "users",
            sa.Column(
                "password_hash",
                sa.String(length=255),
                nullable=False,
                server_default="",  # Migration-only; production has no default
            ),
        )
    else:
        # PostgreSQL: no server_default
        op.add_column(
            "users",
            sa.Column(
                "password_hash",
                sa.String(length=255),
                nullable=False,
            ),
        )
    op.add_column(
        "users",
        sa.Column(
            "role",
            user_role_enum,
            nullable=False,
            server_default="user",
        ),
    )

    # Step 3: Create user_sessions table.
    op.create_table(
        "user_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("token_hash", name="uq_user_sessions_token_hash"),
    )
    op.create_index(
        "ix_user_sessions_user_id", "user_sessions", ["user_id"]
    )
    op.create_index(
        "ix_user_sessions_expires_at", "user_sessions", ["expires_at"]
    )


def downgrade() -> None:
    # Drop user_sessions and its indexes.
    op.drop_index("ix_user_sessions_expires_at", table_name="user_sessions")
    op.drop_index("ix_user_sessions_user_id", table_name="user_sessions")
    op.drop_table("user_sessions")

    # Remove role and password_hash columns.
    op.drop_column("users", "role")
    op.drop_column("users", "password_hash")

    # Drop the enum.
    user_role_enum.drop(op.get_bind())

    # Re-seed the stub user (matching 0012's seed).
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
