# packages/deduplication/src/opencareerbazaar_deduplication/contracts.py
"""Pydantic contracts for cluster persistence and merge inputs/outputs.

These are the package's public input/output types. They mirror the
SQLAlchemy ``job_clusters`` / ``job_cluster_locations`` /
``job_cluster_languages`` shape but live independently so the package
stays SQLAlchemy-free. The persistence layer converts them to ORM
rows.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from opencareerbazaar_shared.enums import (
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

from .enums import MatchReason


class ClusterCanonicalView(BaseModel):
    """The merged display record for one cluster.

    One-to-one with the flat columns on ``job_clusters``. Locations and
    languages live in sibling rows (``ClusterLocationRow`` /
    ``ClusterLanguageRow``) because they're array-shaped.
    """

    model_config = ConfigDict(frozen=True)

    title: str
    description_markdown: str
    description_plain: str | None = None
    posted_at: datetime | None = None
    valid_through: datetime | None = None
    language_of_listing: str | None = None

    employment_type: EmploymentType | None = None
    contract_term: ContractTerm | None = None
    seniority: Seniority | None = None
    category: str | None = None
    job_team: str | None = None
    job_department: str | None = None

    remote_policy: RemotePolicy | None = None
    work_from_anywhere: WfaPolicy | None = None
    wfa_days_per_year: int | None = None
    timezone_overlap_hours: int | None = None
    relocation_offered: bool | None = None
    visa_sponsorship: VisaSponsorship | None = None

    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    salary_equity: bool | None = None
    salary_commission: bool | None = None

    experience_min_years: Decimal | None = None
    experience_max_years: Decimal | None = None
    education_min: EducationLevel | None = None
    skills: list[str] | None = None

    @model_validator(mode="after")
    def _ranges_ordered(self) -> "ClusterCanonicalView":
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            raise ValueError("salary_min must be <= salary_max")
        if (
            self.experience_min_years is not None
            and self.experience_max_years is not None
            and self.experience_min_years > self.experience_max_years
        ):
            raise ValueError("experience_min_years must be <= experience_max_years")
        return self


class ClusterLocationRow(BaseModel):
    """Distinct location row for a cluster; mirrors ``job_cluster_locations``."""

    model_config = ConfigDict(frozen=True)

    raw_text: str
    country_iso2: str | None = None
    region: str | None = None
    city: str | None = None
    is_primary: bool = False

    @field_validator("country_iso2")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.upper() if v else v


class ClusterLanguageRow(BaseModel):
    """Distinct language row for a cluster; mirrors ``job_cluster_languages``."""

    model_config = ConfigDict(frozen=True)

    language_iso639_1: str
    requirement: LanguageRequirement
    level: CefrLevel | None = None
    skills_breakdown: dict[str, str] | None = None
    raw_text: str

    @field_validator("language_iso639_1")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class ClusterMember(BaseModel):
    """One contributor to a cluster, assembled by the persistence layer.

    The merge strategy operates over a list of these and emits a
    ``MergedCluster``.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    job_id: uuid.UUID
    normalized_at: datetime
    view: ClusterCanonicalView
    locations: list[ClusterLocationRow]
    languages: list[ClusterLanguageRow]
    fingerprint_strict: str | None = None
    fingerprint_loose: str | None = None


class MergedCluster(BaseModel):
    """Result of ``MergeStrategy.merge(members)``."""

    model_config = ConfigDict(frozen=True)

    canonical: ClusterCanonicalView
    locations: list[ClusterLocationRow]
    languages: list[ClusterLanguageRow]
    match_reason: MatchReason
