"""Pydantic contracts for LLM match scoring.

The six fit dimensions are the single source of truth for both the subscores
returned by the LLM judge and the weights used to collapse them into one
overall score. ``DIMENSIONS`` fixes their canonical order so scoring stays
deterministic.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from opencareerbazaar_shared.enums import (
    CefrLevel,
    ContractTerm,
    EducationLevel,
    EmploymentType,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
)

DIMENSIONS: tuple[str, ...] = (
    "skills",
    "experience",
    "languages",
    "location_remote",
    "education",
    "salary_fit",
)

RATIONALE_MAX_LENGTH = 2000
"""Upper bound on the LLM rationale length. A short, evidence-grounded
explanation never needs more; the cap keeps a runaway generation from being
persisted verbatim."""


class MatchSubscores(BaseModel):
    """Per-dimension fit scores in ``[0, 1]``.

    Any dimension the job posting does not state is ``None`` and is dropped
    from the overall computation (never treated as a zero).
    """

    skills: float | None = Field(default=None, ge=0, le=1)
    experience: float | None = Field(default=None, ge=0, le=1)
    languages: float | None = Field(default=None, ge=0, le=1)
    location_remote: float | None = Field(default=None, ge=0, le=1)
    education: float | None = Field(default=None, ge=0, le=1)
    salary_fit: float | None = Field(default=None, ge=0, le=1)


class LlmMatchAssessment(BaseModel):
    """Validated LLM judge output: per-dimension subscores plus a rationale."""

    subscores: MatchSubscores
    rationale: str = Field(max_length=RATIONALE_MAX_LENGTH)


class MatchWeights(BaseModel):
    """Non-negative weights for the overall-score weighted average.

    At least one weight must be positive, otherwise no score could ever be
    produced.
    """

    skills: float = Field(ge=0)
    experience: float = Field(ge=0)
    languages: float = Field(ge=0)
    location_remote: float = Field(ge=0)
    education: float = Field(ge=0)
    salary_fit: float = Field(ge=0)

    @model_validator(mode="after")
    def _require_one_positive_weight(self) -> MatchWeights:
        if not any(getattr(self, dimension) > 0 for dimension in DIMENSIONS):
            raise ValueError("at least one weight must be positive")
        return self


class LanguageProficiency(BaseModel):
    """A single language and its CEFR level (``None`` == present, level unknown)."""

    language_iso639_1: str
    level: CefrLevel | None = None


class JobDoc(BaseModel):
    """ORM-free view of a scorable job cluster, the ML feature-extraction input.

    Built app-side from a ``JobCluster`` row (plus its language/location rows);
    this package never imports the ORM. ``cluster_id`` is a stable identifier
    used only for the deterministic training holdout split.
    """

    model_config = ConfigDict(extra="ignore")

    cluster_id: str
    title: str = ""
    description: str = ""
    employment_type: EmploymentType | None = None
    contract_term: ContractTerm | None = None
    seniority: Seniority | None = None
    remote_policy: RemotePolicy | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    experience_min_years: float | None = None
    experience_max_years: float | None = None
    education_min: EducationLevel | None = None
    skills: list[str] = Field(default_factory=list)
    languages: list[LanguageProficiency] = Field(default_factory=list)
    country_iso2: list[str] = Field(default_factory=list)


class ProfileDoc(BaseModel):
    """ORM-free candidate view, the fixed side of a per-profile match model.

    Built app-side from the latest ``ProfileVersion.data``. A model is trained
    per profile, so a single ``ProfileDoc`` is the fit reference for every
    :class:`JobDoc` scored against it.
    """

    model_config = ConfigDict(extra="ignore")

    skills: list[str] = Field(default_factory=list)
    years_experience: float | None = None
    education_level: EducationLevel | None = None
    languages: list[LanguageProficiency] = Field(default_factory=list)
    country_iso2: list[str] = Field(default_factory=list)
    open_to_remote: bool = True
    desired_salary_min: float | None = None


__all__ = [
    "DIMENSIONS",
    "RATIONALE_MAX_LENGTH",
    "JobDoc",
    "LanguageProficiency",
    "LlmMatchAssessment",
    "MatchSubscores",
    "MatchWeights",
    "ProfileDoc",
]
