"""dedup cluster schema

Revision ID: 0003_dedup_schema
Revises: 0002_canonical_schema
Create Date: 2026-05-18 10:00:00.000000

"""

from __future__ import annotations

import hashlib
import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_dedup_schema"
down_revision: Union[str, None] = "0002_canonical_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_MATCH_REASON = ("url", "fingerprint_strict", "fingerprint_loose", "fuzzy_title", "singleton")
_DEDUP_STATUS = ("pending", "in_progress", "done", "failed")

# Enums already created by 0002 that we reuse on job_clusters:
_REUSED_ENUMS = (
    "employment_type_enum",
    "contract_term_enum",
    "seniority_enum",
    "remote_policy_enum",
    "wfa_policy_enum",
    "visa_sponsorship_enum",
    "salary_period_enum",
    "education_level_enum",
)


def _new_enum(name: str, values: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=True, create_type=True)


def _existing_enum(name: str) -> postgresql.ENUM:
    # Use postgresql.ENUM directly so create_type=False is honoured during
    # op.create_table DDL events; sa.Enum loses the flag when adapted for PG.
    return postgresql.ENUM(name=name, create_type=False)


_WS_RE = re.compile(r"\s+")


def _norm(s: object) -> str:
    if s is None:
        return ""
    return _WS_RE.sub(" ", str(s).strip().lower())


def _loose_fp(title: str | None, company: str | None, country: str | None, city: str | None) -> str:
    parts = ["loose", _norm(title), _norm(company), _norm(country), _norm(city)]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    # New enums.
    _new_enum("match_reason_enum", _MATCH_REASON).create(bind, checkfirst=True)
    _new_enum("dedup_job_status_enum", _DEDUP_STATUS).create(bind, checkfirst=True)

    # job_clusters
    op.create_table(
        "job_clusters",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("match_reason", _existing_enum("match_reason_enum"), nullable=False),
        sa.Column("merge_strategy", sa.String(64), nullable=False),
        sa.Column("fingerprint_strict", sa.Text(), nullable=True),
        sa.Column("fingerprint_loose", sa.Text(), nullable=False),
        sa.Column("member_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("merged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description_markdown", sa.Text(), nullable=False),
        sa.Column("description_plain", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_through", sa.DateTime(timezone=True), nullable=True),
        sa.Column("language_of_listing", sa.String(2), nullable=True),
        sa.Column("employment_type", _existing_enum("employment_type_enum"), nullable=True),
        sa.Column("contract_term", _existing_enum("contract_term_enum"), nullable=True),
        sa.Column("seniority", _existing_enum("seniority_enum"), nullable=True),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("job_team", sa.Text(), nullable=True),
        sa.Column("job_department", sa.Text(), nullable=True),
        sa.Column("remote_policy", _existing_enum("remote_policy_enum"), nullable=True),
        sa.Column("work_from_anywhere", _existing_enum("wfa_policy_enum"), nullable=True),
        sa.Column("wfa_days_per_year", sa.Integer(), nullable=True),
        sa.Column("timezone_overlap_hours", sa.Integer(), nullable=True),
        sa.Column("relocation_offered", sa.Boolean(), nullable=True),
        sa.Column("visa_sponsorship", _existing_enum("visa_sponsorship_enum"), nullable=True),
        sa.Column("salary_min", sa.Numeric(12, 2), nullable=True),
        sa.Column("salary_max", sa.Numeric(12, 2), nullable=True),
        sa.Column("salary_currency", sa.String(3), nullable=True),
        sa.Column("salary_period", _existing_enum("salary_period_enum"), nullable=True),
        sa.Column("salary_equity", sa.Boolean(), nullable=True),
        sa.Column("salary_commission", sa.Boolean(), nullable=True),
        sa.Column("experience_min_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("experience_max_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("education_min", _existing_enum("education_level_enum"), nullable=True),
        sa.Column(
            "skills",
            postgresql.ARRAY(sa.Text()).with_variant(sa.JSON(), "sqlite"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="ck_job_clusters_salary_range",
        ),
        sa.CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL "
            "OR experience_min_years <= experience_max_years",
            name="ck_job_clusters_experience_range",
        ),
        sa.CheckConstraint(
            "wfa_days_per_year IS NULL OR (wfa_days_per_year BETWEEN 0 AND 366)",
            name="ck_job_clusters_wfa_days_range",
        ),
        sa.CheckConstraint(
            "timezone_overlap_hours IS NULL OR (timezone_overlap_hours BETWEEN 0 AND 24)",
            name="ck_job_clusters_tz_overlap_range",
        ),
    )
    op.create_index("ix_job_clusters_fp_loose", "job_clusters", ["fingerprint_loose"])

    # job_cluster_locations
    op.create_table(
        "job_cluster_locations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "cluster_id",
            sa.Uuid(),
            sa.ForeignKey("job_clusters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("country_iso2", sa.String(2), nullable=True),
        sa.Column("region", sa.String(255), nullable=True),
        sa.Column("city", sa.String(255), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_job_cluster_locations_cluster",
        "job_cluster_locations",
        ["cluster_id"],
    )
    if is_pg:
        op.execute(
            "CREATE UNIQUE INDEX uq_cluster_locations_primary "
            "ON job_cluster_locations(cluster_id) WHERE is_primary = true"
        )

    # job_cluster_languages
    op.create_table(
        "job_cluster_languages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "cluster_id",
            sa.Uuid(),
            sa.ForeignKey("job_clusters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("language_iso639_1", sa.String(2), nullable=False),
        sa.Column("level", _existing_enum("cefr_level_enum"), nullable=True),
        sa.Column(
            "requirement",
            _existing_enum("language_requirement_enum"),
            nullable=False,
        ),
        sa.Column(
            "skills_breakdown",
            postgresql.JSONB().with_variant(sa.JSON(), "sqlite"),
            nullable=True,
        ),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "cluster_id",
            "language_iso639_1",
            name="uq_job_cluster_languages_cluster_lang",
        ),
    )
    op.create_index(
        "ix_job_cluster_languages_cluster",
        "job_cluster_languages",
        ["cluster_id"],
    )

    # dedup_jobs outbox
    op.create_table(
        "dedup_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "job_version_id",
            sa.Uuid(),
            sa.ForeignKey("job_versions.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "status",
            _existing_enum("dedup_job_status_enum"),
            nullable=False,
        ),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_dedup_jobs_status_enqueued",
        "dedup_jobs",
        ["status", "enqueued_at"],
    )

    # jobs.cluster_id + jobs.cluster_match_reason
    with op.batch_alter_table("jobs") as batch:
        batch.add_column(sa.Column("cluster_id", sa.Uuid(), nullable=True))
        batch.add_column(
            sa.Column(
                "cluster_match_reason",
                _existing_enum("match_reason_enum"),
                nullable=True,
            )
        )
        batch.create_foreign_key(
            "fk_jobs_cluster_id",
            "job_clusters",
            ["cluster_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.create_index("ix_jobs_cluster_id", "jobs", ["cluster_id"])

    # job_versions.fingerprint_loose — add nullable, backfill, then enforce NOT NULL.
    op.add_column(
        "job_versions",
        sa.Column("fingerprint_loose", sa.Text(), nullable=True),
    )

    backfill_sql = sa.text(
        """
        SELECT jv.id,
               jv.title,
               co.display_name AS company_name,
               (SELECT jl.country_iso2 FROM job_locations jl
                WHERE jl.job_version_id = jv.id AND jl.is_primary = true
                LIMIT 1) AS country,
               (SELECT jl.city FROM job_locations jl
                WHERE jl.job_version_id = jv.id AND jl.is_primary = true
                LIMIT 1) AS city
        FROM job_versions jv
        JOIN jobs j ON j.id = jv.job_id
        JOIN companies co ON co.id = j.company_id
        """
    )
    rows = bind.execute(backfill_sql).all()
    for row in rows:
        fp = _loose_fp(row.title, row.company_name, row.country, row.city)
        bind.execute(
            sa.text("UPDATE job_versions SET fingerprint_loose = :fp WHERE id = :id"),
            {"fp": fp, "id": row.id},
        )

    with op.batch_alter_table("job_versions") as batch:
        batch.alter_column("fingerprint_loose", nullable=False)

    op.create_index(
        "ix_job_versions_fp_loose_current",
        "job_versions",
        ["fingerprint_loose"],
        postgresql_where=sa.text("is_current"),
        sqlite_where=sa.text("is_current"),
    )


def downgrade() -> None:
    op.drop_index("ix_job_versions_fp_loose_current", table_name="job_versions")
    with op.batch_alter_table("job_versions") as batch:
        batch.drop_column("fingerprint_loose")

    op.drop_index("ix_jobs_cluster_id", table_name="jobs")
    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("cluster_match_reason")
        batch.drop_column("cluster_id")

    op.drop_index("ix_dedup_jobs_status_enqueued", table_name="dedup_jobs")
    op.drop_table("dedup_jobs")

    op.drop_index("ix_job_cluster_languages_cluster", table_name="job_cluster_languages")
    op.drop_table("job_cluster_languages")

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS uq_cluster_locations_primary")
    op.drop_index("ix_job_cluster_locations_cluster", table_name="job_cluster_locations")
    op.drop_table("job_cluster_locations")

    op.drop_index("ix_job_clusters_fp_loose", table_name="job_clusters")
    op.drop_table("job_clusters")

    sa.Enum(name="dedup_job_status_enum").drop(bind, checkfirst=True)
    sa.Enum(name="match_reason_enum").drop(bind, checkfirst=True)
