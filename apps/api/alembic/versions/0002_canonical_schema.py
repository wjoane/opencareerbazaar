"""canonical job schema

Revision ID: 0002_canonical_schema
Revises: 0001_ingestion_state
Create Date: 2026-05-16 14:00:00.000000

"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_canonical_schema"
down_revision: Union[str, None] = "0001_ingestion_state"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_JOB_STATUS = ("draft", "active", "possibly_inactive", "inactive", "closed")
_NORM_STATUS = ("pending", "completed", "failed")
_EMPLOYMENT_TYPE = (
    "full_time",
    "part_time",
    "contract",
    "internship",
    "temporary",
    "freelance",
    "volunteer",
)
_CONTRACT_TERM = ("permanent", "fixed_term", "temporary", "seasonal", "apprenticeship")
_SENIORITY = (
    "intern",
    "junior",
    "mid",
    "senior",
    "lead",
    "principal",
    "staff",
    "director",
    "executive",
)
_REMOTE_POLICY = ("remote", "hybrid", "onsite")
_WFA_POLICY = ("none", "unlimited", "capped")
_VISA = ("offered", "not_offered", "case_by_case")
_SALARY_PERIOD = ("yearly", "monthly", "weekly", "daily", "hourly", "one_time")
_EDUCATION = ("none", "high_school", "associate", "bachelor", "master", "phd")
_CEFR = ("a1", "a2", "b1", "b2", "c1", "c2", "native")
_LANG_REQ = ("required", "preferred", "nice_to_have")
_COMPANY_SIZE = ("1-10", "11-50", "51-200", "201-500", "501-1000", "1001-5000", "5001+")
_COMPANY_TYPE = (
    "startup",
    "scaleup",
    "enterprise",
    "agency",
    "non_profit",
    "government",
    "educational",
)


def _enum(name: str, values: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=True, create_type=True)


def _jsonb_or_json() -> sa.types.TypeEngine:
    """Use ``jsonb`` on Postgres, fall back to ``json`` on SQLite test runs.

    Required (not optional) so the ``gin (... jsonb_path_ops)`` index below
    matches the column's storage type. SQLite has no ``jsonb`` and silently
    accepts ``json`` strings, so the variant keeps unit tests on
    in-memory SQLite working unchanged.
    """
    return postgresql.JSONB().with_variant(sa.JSON(), "sqlite")


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    if is_pg:
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "companies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name_canonical", sa.String(512), nullable=False, unique=True),
        sa.Column("display_name", sa.String(512), nullable=False),
        sa.Column("website_url", sa.Text(), nullable=True),
        sa.Column("logo_url", sa.Text(), nullable=True),
        sa.Column("hq_country_iso2", sa.String(2), nullable=True),
        sa.Column("company_size_bucket", _enum("company_size_enum", _COMPANY_SIZE), nullable=True),
        sa.Column("company_type", _enum("company_type_enum", _COMPANY_TYPE), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_companies_name_canonical", "companies", ["name_canonical"])
    op.create_index(
        "ix_companies_country_size",
        "companies",
        ["hq_country_iso2", "company_size_bucket"],
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "company_id",
            sa.Uuid(),
            sa.ForeignKey("companies.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "portal_uid",
            sa.Uuid(),
            sa.ForeignKey("ingestion_portals.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("canonical_url", sa.String(2048), nullable=False),
        sa.Column(
            "source_listing_ref_uid",
            sa.Uuid(),
            sa.ForeignKey("source_listing_refs.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "status", _enum("job_status_enum", _JOB_STATUS), nullable=False, server_default="active"
        ),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("portal_uid", "external_id", name="uq_jobs_portal_external"),
    )
    op.create_index("ix_jobs_company_id", "jobs", ["company_id"])
    op.create_index("ix_jobs_portal_uid", "jobs", ["portal_uid"])
    op.create_index(
        "ix_jobs_company_status_active",
        "jobs",
        ["company_id", "status"],
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "job_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "job_id", sa.Uuid(), sa.ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "raw_snapshot_uid",
            sa.Uuid(),
            sa.ForeignKey("raw_listing_snapshots.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "normalizer_job_uid",
            sa.Uuid(),
            sa.ForeignKey("normalizer_jobs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("content_hash", sa.String(128), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "normalization_status", _enum("normalization_status_enum", _NORM_STATUS), nullable=False
        ),
        sa.Column("normalized_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("normalizer_version", sa.String(64), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description_markdown", sa.Text(), nullable=False),
        sa.Column("description_plain", sa.Text(), nullable=True),
        sa.Column("apply_url", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_through", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("language_of_listing", sa.String(2), nullable=True),
        sa.Column(
            "employment_type", _enum("employment_type_enum", _EMPLOYMENT_TYPE), nullable=True
        ),
        sa.Column("contract_term", _enum("contract_term_enum", _CONTRACT_TERM), nullable=True),
        sa.Column("seniority", _enum("seniority_enum", _SENIORITY), nullable=True),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("job_team", sa.Text(), nullable=True),
        sa.Column("job_department", sa.Text(), nullable=True),
        sa.Column("remote_policy", _enum("remote_policy_enum", _REMOTE_POLICY), nullable=True),
        sa.Column("work_from_anywhere", _enum("wfa_policy_enum", _WFA_POLICY), nullable=True),
        sa.Column("wfa_days_per_year", sa.Integer(), nullable=True),
        sa.Column("timezone_overlap_hours", sa.Integer(), nullable=True),
        sa.Column("relocation_offered", sa.Boolean(), nullable=True),
        sa.Column("visa_sponsorship", _enum("visa_sponsorship_enum", _VISA), nullable=True),
        sa.Column("salary_min", sa.Numeric(12, 2), nullable=True),
        sa.Column("salary_max", sa.Numeric(12, 2), nullable=True),
        sa.Column("salary_currency", sa.String(3), nullable=True),
        sa.Column("salary_period", _enum("salary_period_enum", _SALARY_PERIOD), nullable=True),
        sa.Column("salary_equity", sa.Boolean(), nullable=True),
        sa.Column("salary_commission", sa.Boolean(), nullable=True),
        sa.Column("salary_tiers_raw", _jsonb_or_json(), nullable=True),
        sa.Column("experience_min_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("experience_max_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("education_min", _enum("education_level_enum", _EDUCATION), nullable=True),
        sa.Column("skills_raw", sa.Text(), nullable=True),
        sa.Column(
            "skills",
            postgresql.ARRAY(sa.Text()).with_variant(sa.JSON(), "sqlite"),
            nullable=True,
        ),
        sa.Column("extraction_metadata", _jsonb_or_json(), nullable=False, server_default="{}"),
        sa.Column("extraction_errors", _jsonb_or_json(), nullable=False, server_default="[]"),
        sa.Column("partial", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("fingerprint_hash", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("job_id", "content_hash", name="uq_job_versions_job_content"),
        sa.CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="ck_job_versions_salary_range",
        ),
        sa.CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL "
            "OR experience_min_years <= experience_max_years",
            name="ck_job_versions_experience_range",
        ),
        sa.CheckConstraint(
            "wfa_days_per_year IS NULL OR (wfa_days_per_year BETWEEN 0 AND 366)",
            name="ck_job_versions_wfa_days_range",
        ),
        sa.CheckConstraint(
            "timezone_overlap_hours IS NULL OR (timezone_overlap_hours BETWEEN 0 AND 24)",
            name="ck_job_versions_tz_overlap_range",
        ),
    )
    op.create_index("ix_job_versions_job_id", "job_versions", ["job_id"])
    op.create_index(
        "ux_job_versions_current",
        "job_versions",
        ["job_id"],
        unique=True,
        postgresql_where=sa.text("is_current"),
    )
    op.create_index(
        "ix_job_versions_facets",
        "job_versions",
        ["employment_type", "seniority", "remote_policy", sa.text("posted_at DESC")],
        postgresql_where=sa.text("is_current"),
    )
    op.create_index(
        "ix_job_versions_salary",
        "job_versions",
        ["salary_currency", "salary_period", "salary_min", "salary_max"],
        postgresql_where=sa.text("is_current AND salary_min IS NOT NULL"),
    )
    op.create_index(
        "ix_job_versions_visa",
        "job_versions",
        ["visa_sponsorship"],
        postgresql_where=sa.text("is_current AND visa_sponsorship IS NOT NULL"),
    )
    op.create_index(
        "ix_job_versions_wfa",
        "job_versions",
        ["work_from_anywhere", "wfa_days_per_year"],
        postgresql_where=sa.text("is_current AND work_from_anywhere IS NOT NULL"),
    )
    op.create_index(
        "ix_job_versions_posted",
        "job_versions",
        [sa.text("posted_at DESC")],
        postgresql_where=sa.text("is_current"),
    )
    op.create_index(
        "ix_job_versions_fingerprint",
        "job_versions",
        ["fingerprint_hash"],
        postgresql_where=sa.text("is_current"),
    )
    if is_pg:
        op.execute(
            "CREATE INDEX ix_job_versions_extraction_metadata_gin "
            "ON job_versions USING gin (extraction_metadata jsonb_path_ops)"
        )
        op.execute(
            "CREATE INDEX ix_job_versions_skills_gin "
            "ON job_versions USING gin (skills) "
            "WHERE is_current AND skills IS NOT NULL"
        )

    op.create_table(
        "job_locations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "job_version_id",
            sa.Uuid(),
            sa.ForeignKey("job_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("country_iso2", sa.String(2), nullable=True),
        sa.Column("region", sa.String(255), nullable=True),
        sa.Column("city", sa.String(255), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_job_locations_job_version_id", "job_locations", ["job_version_id"])
    op.create_index(
        "ix_job_locations_country",
        "job_locations",
        ["country_iso2"],
        postgresql_where=sa.text("country_iso2 IS NOT NULL"),
    )
    if is_pg:
        op.execute(
            "CREATE INDEX ix_job_locations_city_trgm "
            "ON job_locations USING gin (city gin_trgm_ops) "
            "WHERE city IS NOT NULL"
        )

    op.create_table(
        "job_languages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "job_version_id",
            sa.Uuid(),
            sa.ForeignKey("job_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("language_iso639_1", sa.String(2), nullable=False),
        sa.Column("level", _enum("cefr_level_enum", _CEFR), nullable=True),
        sa.Column("requirement", _enum("language_requirement_enum", _LANG_REQ), nullable=False),
        sa.Column("skills_breakdown", _jsonb_or_json(), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "job_version_id", "language_iso639_1", name="uq_job_languages_version_lang"
        ),
    )
    op.create_index("ix_job_languages_job_version_id", "job_languages", ["job_version_id"])
    op.create_index("ix_job_languages_lang_level", "job_languages", ["language_iso639_1", "level"])


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    op.drop_table("job_languages")
    op.drop_table("job_locations")
    op.drop_table("job_versions")
    op.drop_table("jobs")
    op.drop_table("companies")

    if is_pg:
        for type_name in (
            "company_size_enum",
            "company_type_enum",
            "job_status_enum",
            "normalization_status_enum",
            "employment_type_enum",
            "contract_term_enum",
            "seniority_enum",
            "remote_policy_enum",
            "wfa_policy_enum",
            "visa_sponsorship_enum",
            "salary_period_enum",
            "education_level_enum",
            "cefr_level_enum",
            "language_requirement_enum",
        ):
            op.execute(f"DROP TYPE IF EXISTS {type_name}")
