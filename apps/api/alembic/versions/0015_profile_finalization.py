"""profile finalization: add 'finalized' status + user_profiles.finalized_at (M26)

Adds the immutable ``finalized`` lifecycle state to profiles and its timestamp:
- ``profile_status_enum`` gains the value ``finalized`` (the enum type is created
  in 0012). PostgreSQL cannot add an enum value inside a transaction block, so the
  ``ALTER TYPE ... ADD VALUE`` runs inside ``op.get_context().autocommit_block()``.
- ``user_profiles.finalized_at``: nullable UTC timestamp set when a profile is
  finalized.

Downgrade drops ``finalized_at`` only. The ``finalized`` enum value is
intentionally left in place: PostgreSQL provides no ``ALTER TYPE ... DROP VALUE``,
so removing it would require recreating the type and rewriting every dependent
column. Leaving an unused enum value is harmless and acceptable pre-production
(see spec §11 "PG enum irreversibility").

Revision ID: 0015_profile_finalization
Revises: 0014_user_auth
Create Date: 2026-07-12 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0015_profile_finalization"
down_revision: Union[str, None] = "0014_user_auth"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    # PostgreSQL: ADD VALUE cannot run inside the migration transaction.
    # SQLite stores the enum as a CHECK constraint that is never migrated here
    # (the test schema is built via metadata create_all), so the ALTER is
    # PostgreSQL-only.
    if bind.dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute(
                "ALTER TYPE profile_status_enum ADD VALUE IF NOT EXISTS 'finalized'"
            )

    op.add_column(
        "user_profiles",
        sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    # Only the column is reversible. The 'finalized' enum value stays: PostgreSQL
    # has no ALTER TYPE ... DROP VALUE, and rebuilding the type to remove it is not
    # worth it pre-production. Re-upgrading is a no-op thanks to IF NOT EXISTS.
    op.drop_column("user_profiles", "finalized_at")
