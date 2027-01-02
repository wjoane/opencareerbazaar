"""Pydantic contracts for normalized job records.

These models are the package's public output. They mirror the canonical
schema but live independently so the package stays SQLAlchemy-free.
Persistence layers convert them to ORM rows.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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

from .enums import NormalizationStatus


class NormalizedCompany(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    website_url: str | None = None
    logo_url: str | None = None
    hq_country_iso2: str | None = None
    company_size_bucket: CompanySize | None = None
    company_type: CompanyType | None = None


class NormalizedLocation(BaseModel):
    model_config = ConfigDict(frozen=True)

    raw_text: str
    country_iso2: str | None = None
    region: str | None = None
    city: str | None = None
    is_primary: bool = False

    @field_validator("country_iso2")
    @classmethod
    def _country_upper(cls, v: str | None) -> str | None:
        return v.upper() if v else v


class NormalizedLanguage(BaseModel):
    model_config = ConfigDict(frozen=True)

    language_iso639_1: str
    requirement: LanguageRequirement
    level: CefrLevel | None = None
    skills_breakdown: dict[str, str] | None = None
    raw_text: str

    @field_validator("language_iso639_1")
    @classmethod
    def _lang_lower(cls, v: str) -> str:
        return v.lower()


class ExtractionError(BaseModel):
    model_config = ConfigDict(frozen=True)

    field: str
    strategies_attempted: list[str] = Field(default_factory=list)
    reason: str
    severity: str = "warning"


class NormalizedJobVersion(BaseModel):
    """Output of the normalization pipeline.

    Maps 1:1 to a ``job_versions`` row. The persistence layer
    derives the FK to ``raw_listing_snapshots`` from ``content_hash``.
    """

    model_config = ConfigDict(frozen=True)

    portal_id: str
    external_id: str
    canonical_url: str
    content_hash: str
    normalizer_version: str
    normalization_status: NormalizationStatus
    normalized_at: datetime

    title: str
    description_markdown: str
    description_plain: str | None = None
    apply_url: str | None = None
    posted_at: datetime | None = None
    valid_through: datetime | None = None
    source_url: str
    language_of_listing: str | None = None

    employment_type: EmploymentType | None = None
    contract_term: ContractTerm | None = None
    seniority: Seniority | None = None
    category: str | None = None
    job_team: str | None = None
    job_department: str | None = None

    remote_policy: RemotePolicy | None = None
    work_from_anywhere: WfaPolicy | None = None
    wfa_days_per_year: int | None = Field(default=None, ge=0, le=366)
    timezone_overlap_hours: int | None = Field(default=None, ge=0, le=24)
    relocation_offered: bool | None = None
    visa_sponsorship: VisaSponsorship | None = None

    salary_min: Decimal | None = Field(default=None, ge=0)
    salary_max: Decimal | None = Field(default=None, ge=0)
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    salary_equity: bool | None = None
    salary_commission: bool | None = None
    salary_tiers_raw: list[dict[str, Any]] | None = None

    experience_min_years: Decimal | None = Field(default=None, ge=0, le=80)
    experience_max_years: Decimal | None = Field(default=None, ge=0, le=80)
    education_min: EducationLevel | None = None
    skills_raw: str | None = None
    skills: list[str] | None = None

    extraction_metadata: dict[str, Any] = Field(default_factory=dict)
    extraction_errors: list[ExtractionError] = Field(default_factory=list)
    partial: bool = False
    fingerprint_hash: str
    fingerprint_loose: str

    company: NormalizedCompany
    locations: list[NormalizedLocation] = Field(default_factory=list)
    languages: list[NormalizedLanguage] = Field(default_factory=list)

    @field_validator("salary_currency")
    @classmethod
    def _currency_upper(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if len(v) != 3:
            raise ValueError("salary_currency must be ISO 4217 (3 letters)")
        return v.upper()

    @field_validator("language_of_listing")
    @classmethod
    def _lang_lower(cls, v: str | None) -> str | None:
        return v.lower() if v else v

    @model_validator(mode="after")
    def _check_salary_range(self) -> "NormalizedJobVersion":
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            raise ValueError("salary_min must be <= salary_max")
        return self

    @model_validator(mode="after")
    def _check_experience_range(self) -> "NormalizedJobVersion":
        if (
            self.experience_min_years is not None
            and self.experience_max_years is not None
            and self.experience_min_years > self.experience_max_years
        ):
            raise ValueError("experience_min_years must be <= experience_max_years")
        return self

    @model_validator(mode="after")
    def _check_partial_consistent(self) -> "NormalizedJobVersion":
        if self.partial and not self.extraction_errors:
            raise ValueError("partial=True requires at least one extraction_errors entry")
        return self


__all__ = [
    "NormalizedCompany",
    "NormalizedLocation",
    "NormalizedLanguage",
    "ExtractionError",
    "NormalizedJobVersion",
    "JobStatus",
]
