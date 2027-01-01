"""build_job_doc / build_profile_doc: ORM/profile-data -> ML doc projection (M29-T4)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.core.config import settings
from app.models.cluster import JobCluster, JobClusterLanguage, JobClusterLocation
from app.schemas.clusters import ClusterFilters, LanguageFilter
from app.services.matching.docs import build_job_doc, build_profile_doc
from opencareerbazaar_deduplication import MatchReason
from opencareerbazaar_documents import ProfileData
from opencareerbazaar_shared.enums import (
    CefrLevel,
    EducationLevel,
    LanguageRequirement,
    RemotePolicy,
)

_AS_OF = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _cluster(**kwargs) -> JobCluster:
    defaults = dict(
        id=uuid.uuid4(),
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency-fill-v1",
        fingerprint_loose=f"sha256:{uuid.uuid4().hex}",
        title="Backend Engineer",
        description_markdown="md",
        description_plain="Python and SQL role.",
    )
    defaults.update(kwargs)
    return JobCluster(**defaults)


def test_job_doc_maps_columns_and_children() -> None:
    cluster = _cluster(
        salary_min=Decimal("50000.00"),
        salary_max=Decimal("70000.00"),
        experience_min_years=Decimal("3.0"),
        education_min=EducationLevel.BACHELOR,
        skills=["python", "sql"],
    )
    cluster.languages.append(
        JobClusterLanguage(
            language_iso639_1="en",
            level=CefrLevel.B2,
            requirement=LanguageRequirement.REQUIRED,
            raw_text="English B2",
        )
    )
    cluster.locations.append(
        JobClusterLocation(country_iso2="BE", city="Brussels", raw_text="Brussels")
    )
    cluster.locations.append(JobClusterLocation(country_iso2=None, raw_text="Remote"))

    doc = build_job_doc(cluster)

    assert doc.cluster_id == str(cluster.id)
    assert doc.salary_min == 50000.0 and doc.salary_max == 70000.0
    assert doc.experience_min_years == 3.0
    assert doc.education_min == EducationLevel.BACHELOR
    assert doc.skills == ["python", "sql"]
    assert [(lang.language_iso639_1, lang.level) for lang in doc.languages] == [
        ("en", CefrLevel.B2)
    ]
    assert doc.country_iso2 == ["BE"]


def test_job_doc_truncates_description_like_the_llm_path(monkeypatch) -> None:
    monkeypatch.setattr(settings, "matching_job_description_max_chars", 10)
    cluster = _cluster(description_plain="x" * 50)

    assert build_job_doc(cluster).description == "x" * 10


def test_profile_doc_merges_overlapping_experience_spans() -> None:
    data = ProfileData.model_validate(
        {
            "work_experience": [
                {"title": "Dev", "start_date": "2018-01", "end_date": "2020-01"},
                {"title": "Lead", "start_date": "2019-01", "end_date": "2021-01"},
            ]
        }
    )

    doc = build_profile_doc(data, ClusterFilters(), as_of=_AS_OF)

    assert doc.years_experience == pytest.approx(3.0)


def test_profile_doc_ongoing_role_runs_to_as_of() -> None:
    data = ProfileData.model_validate(
        {"work_experience": [{"title": "Dev", "start_date": "2024-01"}]}
    )

    doc = build_profile_doc(data, ClusterFilters(), as_of=_AS_OF)

    assert doc.years_experience == pytest.approx(2.0)


def test_profile_doc_derives_highest_education_level() -> None:
    data = ProfileData.model_validate(
        {
            "education": [
                {"degree": "B.Sc. Computer Science"},
                {"degree": "PhD in Machine Learning"},
            ]
        }
    )

    doc = build_profile_doc(data, ClusterFilters(), as_of=_AS_OF)

    assert doc.education_level == EducationLevel.PHD


def test_profile_doc_dedupes_top_level_and_experience_skills() -> None:
    data = ProfileData.model_validate(
        {
            "skills": ["Python", "SQL"],
            "work_experience": [
                {"title": "Dev", "skills": ["python", "Airflow"]},
            ],
        }
    )

    doc = build_profile_doc(data, ClusterFilters(), as_of=_AS_OF)

    assert doc.skills == ["Python", "SQL", "Airflow"]


def test_profile_doc_preferences_come_from_the_filter() -> None:
    filters = ClusterFilters(
        remote_policy=[RemotePolicy.ONSITE],
        country_iso2=["BE", "NL"],
        salary_min=Decimal("60000"),
        languages=[LanguageFilter(language_iso639_1="en", level=CefrLevel.C1)],
    )

    doc = build_profile_doc(ProfileData(), filters, as_of=_AS_OF)

    assert doc.open_to_remote is False
    assert doc.country_iso2 == ["BE", "NL"]
    assert doc.desired_salary_min == 60000.0
    assert [(lang.language_iso639_1, lang.level) for lang in doc.languages] == [
        ("en", CefrLevel.C1)
    ]


def test_profile_doc_unstated_fields_stay_neutral() -> None:
    doc = build_profile_doc(ProfileData(), ClusterFilters(), as_of=_AS_OF)

    assert doc.years_experience is None
    assert doc.education_level is None
    assert doc.skills == [] and doc.languages == [] and doc.country_iso2 == []
    assert doc.open_to_remote is True
    assert doc.desired_salary_min is None
