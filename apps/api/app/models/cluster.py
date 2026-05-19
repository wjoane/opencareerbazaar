"""SQLAlchemy 2 models for the cross-portal cluster schema.

Companion to ``canonical.py``. Persistence of merged-cluster records
produced by ``apps/api/app/services/deduplication``.

Enums owned by this component (``match_reason_enum``,
``dedup_job_status_enum``) use ``create_type=True`` so Alembic and SQLite
tests both pick them up. Enums already owned by ``canonical.py``
(``employment_type_enum`` etc.) use ``create_type=False`` to avoid
duplicate-type errors when both modules are imported in the same process.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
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
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason
from jobfitengine_normalization.enums import (
    CefrLevel,
    ContractTerm,
    EducationLevel,
    EmploymentType,
    LanguageRequirement,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
    VisaSponsorship,
    WfaPolicy,
)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _pg_enum_new(py_enum_cls: type, name: str) -> SAEnum:
    """Create a SQLAlchemy Enum for a type owned by this component."""
    return SAEnum(
        py_enum_cls,
        name=name,
        create_type=True,
        values_callable=lambda e: [m.value for m in e],
        native_enum=True,
    )


def _pg_enum_existing(py_enum_cls: type, name: str) -> SAEnum:
    """Reference a SQLAlchemy Enum type already defined in canonical.py."""
    return SAEnum(
        py_enum_cls,
        name=name,
        create_type=False,
        values_callable=lambda e: [m.value for m in e],
        native_enum=True,
    )


class JobCluster(Base):
    __tablename__ = "job_clusters"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    match_reason: Mapped[MatchReason] = mapped_column(
        _pg_enum_new(MatchReason, "match_reason_enum"), nullable=False,
    )
    merge_strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint_strict: Mapped[str | None] = mapped_column(Text, nullable=True)
    fingerprint_loose: Mapped[str] = mapped_column(Text, nullable=False)
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    merged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow,
    )

    title: Mapped[str] = mapped_column(Text, nullable=False)
    description_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    description_plain: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    language_of_listing: Mapped[str | None] = mapped_column(String(2), nullable=True)

    employment_type: Mapped[EmploymentType | None] = mapped_column(
        _pg_enum_existing(EmploymentType, "employment_type_enum"), nullable=True,
    )
    contract_term: Mapped[ContractTerm | None] = mapped_column(
        _pg_enum_existing(ContractTerm, "contract_term_enum"), nullable=True,
    )
    seniority: Mapped[Seniority | None] = mapped_column(
        _pg_enum_existing(Seniority, "seniority_enum"), nullable=True,
    )
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_team: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_department: Mapped[str | None] = mapped_column(Text, nullable=True)

    remote_policy: Mapped[RemotePolicy | None] = mapped_column(
        _pg_enum_existing(RemotePolicy, "remote_policy_enum"), nullable=True,
    )
    work_from_anywhere: Mapped[WfaPolicy | None] = mapped_column(
        _pg_enum_existing(WfaPolicy, "wfa_policy_enum"), nullable=True,
    )
    wfa_days_per_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timezone_overlap_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relocation_offered: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    visa_sponsorship: Mapped[VisaSponsorship | None] = mapped_column(
        _pg_enum_existing(VisaSponsorship, "visa_sponsorship_enum"), nullable=True,
    )

    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    salary_period: Mapped[SalaryPeriod | None] = mapped_column(
        _pg_enum_existing(SalaryPeriod, "salary_period_enum"), nullable=True,
    )
    salary_equity: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    salary_commission: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    experience_min_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    experience_max_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    education_min: Mapped[EducationLevel | None] = mapped_column(
        _pg_enum_existing(EducationLevel, "education_level_enum"), nullable=True,
    )
    skills: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text).with_variant(JSON, "sqlite"), nullable=True,
    )

    locations: Mapped[list["JobClusterLocation"]] = relationship(
        back_populates="cluster", cascade="all, delete-orphan",
    )
    languages: Mapped[list["JobClusterLanguage"]] = relationship(
        back_populates="cluster", cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="ck_job_clusters_salary_range",
        ),
        CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL "
            "OR experience_min_years <= experience_max_years",
            name="ck_job_clusters_experience_range",
        ),
        CheckConstraint(
            "wfa_days_per_year IS NULL OR (wfa_days_per_year BETWEEN 0 AND 366)",
            name="ck_job_clusters_wfa_days_range",
        ),
        CheckConstraint(
            "timezone_overlap_hours IS NULL OR (timezone_overlap_hours BETWEEN 0 AND 24)",
            name="ck_job_clusters_tz_overlap_range",
        ),
        Index("ix_job_clusters_fp_loose", "fingerprint_loose"),
    )


class JobClusterLocation(Base):
    __tablename__ = "job_cluster_locations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cluster_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_clusters.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    country_iso2: Mapped[str | None] = mapped_column(String(2), nullable=True)
    region: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    cluster: Mapped[JobCluster] = relationship(back_populates="locations")


class JobClusterLanguage(Base):
    __tablename__ = "job_cluster_languages"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cluster_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_clusters.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    language_iso639_1: Mapped[str] = mapped_column(String(2), nullable=False)
    level: Mapped[CefrLevel | None] = mapped_column(
        _pg_enum_existing(CefrLevel, "cefr_level_enum"), nullable=True,
    )
    requirement: Mapped[LanguageRequirement] = mapped_column(
        _pg_enum_existing(LanguageRequirement, "language_requirement_enum"), nullable=False,
    )
    skills_breakdown: Mapped[dict[str, str] | None] = mapped_column(
        JSONB().with_variant(JSON, "sqlite"), nullable=True,
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)

    cluster: Mapped[JobCluster] = relationship(back_populates="languages")

    __table_args__ = (
        UniqueConstraint(
            "cluster_id", "language_iso639_1",
            name="uq_job_cluster_languages_cluster_lang",
        ),
    )


class DedupJob(Base):
    __tablename__ = "dedup_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_versions.id", ondelete="CASCADE"),
        nullable=False, unique=True,
    )
    status: Mapped[DedupJobStatus] = mapped_column(
        _pg_enum_new(DedupJobStatus, "dedup_job_status_enum"), nullable=False,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    enqueued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow,
    )
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )

    __table_args__ = (
        Index("ix_dedup_jobs_status_enqueued", "status", "enqueued_at"),
    )
