"""SQLAlchemy 2 models for the canonical job schema.

Companion to the ingestion-state models in ``ingestion.py``. Persistence
of normalized job records produced by ``packages/normalization``.

Enums are declared via ``sqlalchemy.Enum(PyStrEnum, name='...', create_type=True)``
so the same model definitions work on Postgres (native ENUM types) and
on SQLite (VARCHAR + CHECK) for unit tests.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models._utils import _pg_enum_owned, _pg_enum_ref, _utcnow
from app.models.ingestion import IngestionPortal
from opencareerbazaar_deduplication import MatchReason
from opencareerbazaar_normalization import NormalizationStatus
from opencareerbazaar_shared.enums import (
    CefrLevel,
    CompanySize,
    CompanyType,
    ContractTerm,
    EducationLevel,
    EmploymentType,
    JobStatus,
    LanguageRequirement,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
    VisaSponsorship,
    WfaPolicy,
)


_pg_enum = _pg_enum_owned


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name_canonical: Mapped[str] = mapped_column(
        String(512), unique=True, nullable=False, index=True
    )
    display_name: Mapped[str] = mapped_column(String(512), nullable=False)
    match_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    ats_portal: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ats_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
    ats_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    website_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    logo_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    hq_country_iso2: Mapped[str | None] = mapped_column(String(2), nullable=True)
    company_size_bucket: Mapped[CompanySize | None] = mapped_column(
        _pg_enum(CompanySize, "company_size_enum"), nullable=True
    )
    company_type: Mapped[CompanyType | None] = mapped_column(
        _pg_enum(CompanyType, "company_type_enum"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        # ``text_pattern_ops`` so the ``match_key LIKE 'token%'`` prefix anchor
        # in CompanyResolver._by_fuzzy is index-served regardless of the
        # database collation (a default-collation B-tree cannot serve it). The
        # opclass index still serves the equality lookup in _by_match_key.
        Index(
            "ix_companies_match_key",
            "match_key",
            postgresql_ops={"match_key": "text_pattern_ops"},
        ),
        Index("ix_companies_ats_portal_slug", "ats_portal", "ats_slug"),
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    portal_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ingestion_portals.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_listing_ref_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("source_listing_refs.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    status: Mapped[JobStatus] = mapped_column(
        _pg_enum(JobStatus, "job_status_enum"),
        nullable=False,
        default=JobStatus.ACTIVE,
    )
    cluster_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_clusters.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    cluster_match_reason: Mapped["MatchReason | None"] = mapped_column(
        _pg_enum_ref(MatchReason, "match_reason_enum"),
        nullable=True,
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    versions: Mapped[list["JobVersion"]] = relationship(
        back_populates="job",
        cascade="all, delete-orphan",
    )
    portal: Mapped["IngestionPortal"] = relationship(
        foreign_keys=[portal_uid],
        viewonly=True,
    )

    __table_args__ = (
        UniqueConstraint("portal_uid", "external_id", name="uq_jobs_portal_external"),
        Index("ix_jobs_company_status", "company_id", "status"),
    )


class JobVersion(Base):
    __tablename__ = "job_versions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    raw_snapshot_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("raw_listing_snapshots.id", ondelete="RESTRICT"),
        nullable=True,
    )
    normalizer_job_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("normalizer_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    normalization_status: Mapped[NormalizationStatus] = mapped_column(
        _pg_enum(NormalizationStatus, "normalization_status_enum"),
        nullable=False,
    )
    normalized_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
    )
    normalizer_version: Mapped[str] = mapped_column(String(64), nullable=False)

    title: Mapped[str] = mapped_column(Text, nullable=False)
    description_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    description_plain: Mapped[str | None] = mapped_column(Text, nullable=True)
    apply_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    language_of_listing: Mapped[str | None] = mapped_column(String(2), nullable=True)

    employment_type: Mapped[EmploymentType | None] = mapped_column(
        _pg_enum(EmploymentType, "employment_type_enum"),
        nullable=True,
    )
    contract_term: Mapped[ContractTerm | None] = mapped_column(
        _pg_enum(ContractTerm, "contract_term_enum"),
        nullable=True,
    )
    seniority: Mapped[Seniority | None] = mapped_column(
        _pg_enum(Seniority, "seniority_enum"),
        nullable=True,
    )
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_team: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_department: Mapped[str | None] = mapped_column(Text, nullable=True)

    remote_policy: Mapped[RemotePolicy | None] = mapped_column(
        _pg_enum(RemotePolicy, "remote_policy_enum"),
        nullable=True,
    )
    work_from_anywhere: Mapped[WfaPolicy | None] = mapped_column(
        _pg_enum(WfaPolicy, "wfa_policy_enum"),
        nullable=True,
    )
    wfa_days_per_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timezone_overlap_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relocation_offered: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    visa_sponsorship: Mapped[VisaSponsorship | None] = mapped_column(
        _pg_enum(VisaSponsorship, "visa_sponsorship_enum"),
        nullable=True,
    )

    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    salary_period: Mapped[SalaryPeriod | None] = mapped_column(
        _pg_enum(SalaryPeriod, "salary_period_enum"),
        nullable=True,
    )
    salary_equity: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    salary_commission: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    salary_tiers_raw: Mapped[Any | None] = mapped_column(
        JSONB().with_variant(JSON, "sqlite"),
        nullable=True,
    )

    experience_min_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    experience_max_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    education_min: Mapped[EducationLevel | None] = mapped_column(
        _pg_enum(EducationLevel, "education_level_enum"),
        nullable=True,
    )
    skills_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    skills: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text).with_variant(JSON, "sqlite"),
        nullable=True,
    )

    extraction_metadata: Mapped[dict[str, Any]] = mapped_column(
        JSONB().with_variant(JSON, "sqlite"),
        nullable=False,
        default=dict,
    )
    extraction_errors: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB().with_variant(JSON, "sqlite"),
        nullable=False,
        default=list,
    )
    partial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fingerprint_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    fingerprint_loose: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=_utcnow,
    )

    job: Mapped[Job] = relationship(back_populates="versions")
    locations: Mapped[list["JobLocation"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
    )
    languages: Mapped[list["JobLanguage"]] = relationship(
        back_populates="version",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("job_id", "content_hash", name="uq_job_versions_job_content"),
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="ck_job_versions_salary_range",
        ),
        CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL "
            "OR experience_min_years <= experience_max_years",
            name="ck_job_versions_experience_range",
        ),
        CheckConstraint(
            "wfa_days_per_year IS NULL OR (wfa_days_per_year BETWEEN 0 AND 366)",
            name="ck_job_versions_wfa_days_range",
        ),
        CheckConstraint(
            "timezone_overlap_hours IS NULL OR (timezone_overlap_hours BETWEEN 0 AND 24)",
            name="ck_job_versions_tz_overlap_range",
        ),
    )


class JobLocation(Base):
    __tablename__ = "job_locations"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    country_iso2: Mapped[str | None] = mapped_column(String(2), nullable=True)
    region: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    version: Mapped[JobVersion] = relationship(back_populates="locations")


class JobLanguage(Base):
    __tablename__ = "job_languages"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_versions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    language_iso639_1: Mapped[str] = mapped_column(String(2), nullable=False)
    level: Mapped[CefrLevel | None] = mapped_column(
        _pg_enum(CefrLevel, "cefr_level_enum"),
        nullable=True,
    )
    requirement: Mapped[LanguageRequirement] = mapped_column(
        _pg_enum(LanguageRequirement, "language_requirement_enum"),
        nullable=False,
    )
    skills_breakdown: Mapped[dict[str, str] | None] = mapped_column(
        JSONB().with_variant(JSON, "sqlite"),
        nullable=True,
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)

    version: Mapped[JobVersion] = relationship(back_populates="languages")

    __table_args__ = (
        UniqueConstraint(
            "job_version_id",
            "language_iso639_1",
            name="uq_job_languages_version_lang",
        ),
    )
