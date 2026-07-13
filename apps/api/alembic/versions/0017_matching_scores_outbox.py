"""match_scores, match_scoring_jobs, match_dispatch_state (M27)

Adds the score-persistence and scoring-dispatch schema:

- ``match_scores``: one fit score per ``(profile_id, cluster_id)`` pair, with a
  ``NUMERIC(4,3)`` score constrained to ``[0, 1]``, optional subscores/rationale,
  provenance (source enum, prompt key/version), and never-overwritten feedback.
  Indexed ``(profile_id, score DESC)`` for the matches page.
- ``match_scoring_jobs``: the scoring outbox (plain-text status like the other
  outboxes), one row per pair.
- ``match_dispatch_state``: singleton watermark row (``id = 1``) driving the
  continuous dispatch tick; the single row is seeded here.

Domain-table controlled vocabularies use native PG enums
(``match_score_source_enum``, ``match_feedback_enum``); the outbox status stays
plain text. ``JSONB`` degrades to ``JSON`` on the sqlite test schema.

Downgrade drops the three tables and the two enum types.

Revision ID: 0017_matching_scores_outbox
Revises: 0016_profile_match_filters
Create Date: 2026-07-12 00:00:00.000000

"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017_matching_scores_outbox"
down_revision: Union[str, None] = "0016_profile_match_filters"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

match_score_source = sa.Enum(
    "llm", "model", "feedback", name="match_score_source_enum"
)
match_feedback = sa.Enum(
    "up", "down", "dismissed", name="match_feedback_enum"
)


def upgrade() -> None:
    op.create_table(
        "match_scores",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("cluster_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Numeric(4, 3), nullable=False),
        sa.Column(
            "subscores",
            postgresql.JSONB().with_variant(sa.JSON(), "sqlite"),
            nullable=True,
        ),
        sa.Column("rationale", sa.Text(), nullable=True),
        sa.Column("source", match_score_source, nullable=False),
        sa.Column("prompt_key", sa.String(), nullable=True),
        sa.Column("prompt_version", sa.Integer(), nullable=True),
        sa.Column("feedback", match_feedback, nullable=True),
        sa.Column("feedback_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["user_profiles.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["cluster_id"], ["job_clusters.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "profile_id", "cluster_id", name="uq_match_scores_profile_cluster"
        ),
        sa.CheckConstraint(
            "score >= 0 AND score <= 1", name="ck_match_scores_score_range"
        ),
    )
    op.create_index(
        "ix_match_scores_profile_score",
        "match_scores",
        ["profile_id", sa.text("score DESC")],
    )

    op.create_table(
        "match_scoring_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("profile_id", sa.Uuid(), nullable=False),
        sa.Column("cluster_id", sa.Uuid(), nullable=False),
        sa.Column(
            "status", sa.String(length=32), nullable=False, server_default="queued"
        ),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_error", sa.String(length=1000), nullable=True),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["profile_id"], ["user_profiles.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["cluster_id"], ["job_clusters.id"], ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "profile_id", "cluster_id", name="uq_match_scoring_jobs_profile_cluster"
        ),
    )
    op.create_index(
        "ix_match_scoring_jobs_status", "match_scoring_jobs", ["status"]
    )

    op.create_table(
        "match_dispatch_state",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("enhancer_watermark", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("id = 1", name="ck_match_dispatch_state_singleton"),
    )
    dispatch_state = sa.table(
        "match_dispatch_state",
        sa.column("id", sa.SmallInteger()),
        sa.column("enhancer_watermark", sa.DateTime(timezone=True)),
        sa.column("updated_at", sa.DateTime(timezone=True)),
    )
    op.bulk_insert(
        dispatch_state,
        [
            {
                "id": 1,
                "enhancer_watermark": None,
                "updated_at": datetime.now(tz=timezone.utc),
            }
        ],
    )


def downgrade() -> None:
    op.drop_table("match_dispatch_state")
    op.drop_index("ix_match_scoring_jobs_status", table_name="match_scoring_jobs")
    op.drop_table("match_scoring_jobs")
    op.drop_index("ix_match_scores_profile_score", table_name="match_scores")
    op.drop_table("match_scores")
    match_feedback.drop(op.get_bind(), checkfirst=True)
    match_score_source.drop(op.get_bind(), checkfirst=True)
