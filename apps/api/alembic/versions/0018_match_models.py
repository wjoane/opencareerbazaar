"""match_models registry + match_scores.model_version_id (M29)

Adds the app-side model registry pointing at MLflow:

- ``match_models``: one row per trained (or in-flight) per-profile scoring model.
  ``status`` is a native PG enum ``match_model_status_enum(candidate, active,
  rejected, retired)``. The MLflow pointers (``mlflow_run_id`` /
  ``mlflow_model_uri``) and holdout metrics (``holdout_mae`` / ``holdout_r2``)
  are NULL while training is in flight. A **partial unique index**
  ``uq_match_models_active_per_profile`` on ``(profile_id) WHERE status =
  'active'`` guarantees at most one active model per profile while allowing any
  number of candidate/rejected/retired rows.
- ``match_scores.model_version_id``: NULL UUID FK to ``match_models(id)`` with
  ``ON DELETE SET NULL`` — the provenance discriminator distinguishing model-
  scored rows from LLM-scored rows, used by feedback-clear (M28-T2).

Downgrade drops the column, the table (and its index), and the enum type.

Revision ID: 0018_match_models
Revises: 0017_matching_scores_outbox
Create Date: 2026-07-13 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0018_match_models"
down_revision: Union[str, None] = "0017_matching_scores_outbox"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

match_model_status = sa.Enum(
    "candidate", "active", "rejected", "retired", name="match_model_status_enum"
)


def upgrade() -> None:
    op.create_table(
        "match_models",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("status", match_model_status, nullable=False),
        sa.Column("feature_extractor", sa.String(), nullable=False),
        sa.Column("mlflow_run_id", sa.String(), nullable=True),
        sa.Column("mlflow_model_uri", sa.String(), nullable=True),
        sa.Column(
            "label_count", sa.Integer(), nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "feedback_label_count",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("0"),
        ),
        sa.Column("holdout_mae", sa.Numeric(), nullable=True),
        sa.Column("holdout_r2", sa.Numeric(), nullable=True),
        sa.Column("trained_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["user_profiles.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "uq_match_models_active_per_profile",
        "match_models",
        ["profile_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )

    with op.batch_alter_table("match_scores", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "model_version_id",
                sa.Uuid(),
                sa.ForeignKey(
                    "match_models.id",
                    name="fk_match_scores_model_version_id",
                    ondelete="SET NULL",
                ),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("match_scores", schema=None) as batch_op:
        batch_op.drop_column("model_version_id")
    op.drop_index(
        "uq_match_models_active_per_profile", table_name="match_models"
    )
    op.drop_table("match_models")
    match_model_status.drop(op.get_bind(), checkfirst=True)
