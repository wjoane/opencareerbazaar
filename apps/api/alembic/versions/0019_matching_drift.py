"""match_scores drift bookkeeping + match_trickle_state (M30)

Adds the surfaces the drift check and daily trickle rely on:

- ``match_scores.model_predicted`` (``NUMERIC(4,3)`` NULL): what the active
  model predicted for the pair at label time, captured from the row's own model
  score when a label (LLM or feedback) overwrites a model-scored row. NULL when
  no model prediction was available. Lets drift be measured without reloading a
  model artifact.
- ``match_scores.label_updated_at`` (``TIMESTAMPTZ`` NULL): when the row last
  became a training label. The model path is not a label and never sets it.
- ``match_trickle_state``: one row per profile (``profile_id`` PK, FK to
  ``user_profiles`` CASCADE) with ``last_run_at`` gating the daily LLM trickle.

Downgrade drops the table and the two ``match_scores`` columns.

Revision ID: 0019_matching_drift
Revises: 0018_match_models
Create Date: 2026-07-14 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0019_matching_drift"
down_revision: Union[str, None] = "0018_match_models"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("match_scores", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("model_predicted", sa.Numeric(4, 3), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                "label_updated_at", sa.DateTime(timezone=True), nullable=True
            )
        )

    op.create_table(
        "match_trickle_state",
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("last_run_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("profile_id"),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["user_profiles.id"], ondelete="CASCADE"
        ),
    )


def downgrade() -> None:
    op.drop_table("match_trickle_state")
    with op.batch_alter_table("match_scores", schema=None) as batch_op:
        batch_op.drop_column("label_updated_at")
        batch_op.drop_column("model_predicted")
