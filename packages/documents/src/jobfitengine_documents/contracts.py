"""Pydantic contracts for extracted candidate profiles.

``ProfileData`` is three contracts in one: the LLM extraction output schema,
the shape of ``profile_versions.data`` in the database, and the PATCH body of
the profile API. Every field is optional — extraction must never fabricate,
so anything the resume does not state stays ``None``/empty. Unknown keys are
ignored (not fatal) because LLM output may carry stray keys.

Dates are plain strings (``"YYYY"`` or ``"YYYY-MM"``): resumes state dates in
too many shapes to force ``date`` parsing at the extraction boundary.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class _ProfileModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ContactInfo(_ProfileModel):
    name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: list[str] = Field(default_factory=list)


class WorkExperience(_ProfileModel):
    employer: str | None = None
    title: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    description: str | None = None
    skills: list[str] = Field(default_factory=list)


class EducationEntry(_ProfileModel):
    institution: str | None = None
    degree: str | None = None
    field_of_study: str | None = None
    start_year: int | None = None
    end_year: int | None = None
    notes: str | None = None


class Certification(_ProfileModel):
    name: str | None = None
    issuer: str | None = None
    year: int | None = None


class LanguageSkill(_ProfileModel):
    language: str | None = None
    level: str | None = None


class ProfileData(_ProfileModel):
    contact: ContactInfo | None = None
    summary: str | None = None
    work_experience: list[WorkExperience] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    languages: list[LanguageSkill] = Field(default_factory=list)
    skills: list[str] = Field(default_factory=list)


__all__ = [
    "Certification",
    "ContactInfo",
    "EducationEntry",
    "LanguageSkill",
    "ProfileData",
    "WorkExperience",
]
