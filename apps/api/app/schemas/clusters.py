from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator

from opencareerbazaar_deduplication import MatchReason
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


class IncludeUnknownField(StrEnum):
    EMPLOYMENT_TYPE = "employment_type"
    SENIORITY = "seniority"
    REMOTE_POLICY = "remote_policy"
    CONTRACT_TERM = "contract_term"
    VISA_SPONSORSHIP = "visa_sponsorship"
    EDUCATION_MIN = "education_min"
    SALARY = "salary"
    COUNTRY = "country"
    SKILLS = "skills"
    LANGUAGE = "language"


class SortDirection(StrEnum):
    ASC = "asc"
    DESC = "desc"


class SortField(StrEnum):
    POSTED_AT = "posted_at"
    MEMBER_COUNT = "member_count"
    SALARY_MIN = "salary_min"
    CREATED_AT = "created_at"


class LanguageFilter(BaseModel):
    language_iso639_1: str
    level: CefrLevel | None = None

    @field_validator("language_iso639_1")
    @classmethod
    def _validate_iso(cls, value: str) -> str:
        normalized = value.strip().lower()
        if len(normalized) != 2 or not normalized.isalpha():
            raise ValueError("language_iso639_1 must be exactly two letters")
        return normalized


class ClusterFilters(BaseModel):
    q: str | None = Field(default=None, max_length=200)
    portal_ids: list[str] | None = None
    employment_type: list[EmploymentType] | None = None
    seniority: list[Seniority] | None = None
    remote_policy: list[RemotePolicy] | None = None
    contract_term: list[ContractTerm] | None = None
    visa_sponsorship: list[VisaSponsorship] | None = None
    education_min: EducationLevel | None = None
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    country_iso2: list[str] | None = None
    skills: list[str] | None = None
    skills_exclude: list[str] | None = None
    languages: list[LanguageFilter] | None = None
    include_unknown: list[IncludeUnknownField] | None = None

    @model_validator(mode="after")
    def _skills_no_overlap(self) -> "ClusterFilters":
        if not self.skills or not self.skills_exclude:
            return self
        inc = {s.lower() for s in self.skills}
        exc = {s.lower() for s in self.skills_exclude}
        overlap = inc & exc
        if overlap:
            raise ValueError(
                f"skills and skills_exclude must not overlap; "
                f"same skill listed in both: {sorted(overlap)}"
            )
        return self


class ClusterSort(BaseModel):
    field: SortField = SortField.CREATED_AT
    direction: SortDirection = SortDirection.DESC


class ClusterPage(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class ClusterSearchRequest(BaseModel):
    filters: ClusterFilters | None = None
    sort: ClusterSort = Field(default_factory=ClusterSort)
    page: ClusterPage = Field(default_factory=ClusterPage)


class ClusterLocationSummary(BaseModel):
    country_iso2: str | None
    city: str | None
    is_primary: bool


class ClusterSourcePortalSummary(BaseModel):
    portal_id: str
    portal_name: str
    portal_icon_filename: str | None = None


class ClusterPortalsResponse(BaseModel):
    portals: list[ClusterSourcePortalSummary]


class ClusterSummary(BaseModel):
    id: uuid.UUID
    title: str
    member_count: int
    posted_at: datetime | None
    employment_type: EmploymentType | None
    seniority: Seniority | None
    remote_policy: RemotePolicy | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    salary_period: SalaryPeriod | None
    locations: list[ClusterLocationSummary]
    skills: list[str] | None
    source_portals: list[ClusterSourcePortalSummary] = Field(default_factory=list)


class ClusterSearchResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ClusterSummary]


class ClusterLocationDetail(BaseModel):
    country_iso2: str | None
    region: str | None
    city: str | None
    raw_text: str
    is_primary: bool


class ClusterLanguageDetail(BaseModel):
    language_iso639_1: str
    level: CefrLevel | None
    requirement: LanguageRequirement
    raw_text: str


class ClusterMemberJob(BaseModel):
    job_id: uuid.UUID
    canonical_url: str
    portal_id: str
    portal_name: str
    portal_icon_filename: str | None = None


class ClusterDetailResponse(BaseModel):
    id: uuid.UUID
    title: str
    description_markdown: str
    description_plain: str | None
    posted_at: datetime | None
    valid_through: datetime | None
    language_of_listing: str | None
    employment_type: EmploymentType | None
    contract_term: ContractTerm | None
    seniority: Seniority | None
    category: str | None
    job_team: str | None
    job_department: str | None
    remote_policy: RemotePolicy | None
    work_from_anywhere: WfaPolicy | None
    wfa_days_per_year: int | None
    timezone_overlap_hours: int | None
    relocation_offered: bool | None
    visa_sponsorship: VisaSponsorship | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    salary_period: SalaryPeriod | None
    salary_equity: bool | None
    salary_commission: bool | None
    experience_min_years: Decimal | None
    experience_max_years: Decimal | None
    education_min: EducationLevel | None
    skills: list[str] | None
    member_count: int
    match_reason: MatchReason
    merged_at: datetime
    created_at: datetime
    updated_at: datetime
    locations: list[ClusterLocationDetail]
    languages: list[ClusterLanguageDetail]
    members: list[ClusterMemberJob]
