from __future__ import annotations

import pytest

from opencareerbazaar_matching import (
    FIT_FEATURE_NAMES,
    JobDoc,
    LanguageProficiency,
    ProfileDoc,
    TfidfStructuredExtractor,
    compute_fit_features,
    fit_feature_vector,
)
from opencareerbazaar_shared.enums import CefrLevel, EducationLevel, RemotePolicy


def _job(**overrides: object) -> JobDoc:
    base: dict[str, object] = {
        "cluster_id": overrides.pop("cluster_id", "c1"),
        "title": overrides.pop("title", "Senior Python Engineer"),
        "description": overrides.pop(
            "description", "Build scalable backend services with FastAPI and SQL."
        ),
    }
    base.update(overrides)
    return JobDoc(**base)


def test_fit_feature_names_match_subscore_dimensions() -> None:
    assert FIT_FEATURE_NAMES == (
        "skills",
        "experience",
        "languages",
        "location_remote",
        "education",
        "salary_fit",
    )


def test_skills_overlap_ratio() -> None:
    profile = ProfileDoc(skills=["Python", "SQL"])
    job = _job(skills=["python", "sql", "go", "rust"])
    assert compute_fit_features(profile, job)["skills"] == pytest.approx(0.5)


def test_skills_neutral_when_job_lists_none() -> None:
    profile = ProfileDoc(skills=["Python"])
    assert compute_fit_features(profile, _job(skills=[]))["skills"] == pytest.approx(0.5)


def test_experience_fit_meets_and_partial() -> None:
    job = _job(experience_min_years=4.0)
    assert compute_fit_features(ProfileDoc(years_experience=6.0), job)["experience"] == 1.0
    assert compute_fit_features(ProfileDoc(years_experience=2.0), job)[
        "experience"
    ] == pytest.approx(0.5)
    assert compute_fit_features(ProfileDoc(), job)["experience"] == pytest.approx(0.5)


def test_language_fit_uses_cefr_order() -> None:
    job = _job(languages=[LanguageProficiency(language_iso639_1="de", level=CefrLevel.B2)])
    covers = ProfileDoc(languages=[LanguageProficiency(language_iso639_1="de", level=CefrLevel.C1)])
    below = ProfileDoc(languages=[LanguageProficiency(language_iso639_1="de", level=CefrLevel.A2)])
    missing = ProfileDoc(
        languages=[LanguageProficiency(language_iso639_1="fr", level=CefrLevel.C2)]
    )
    assert compute_fit_features(covers, job)["languages"] == 1.0
    # A2 is rank 1, B2 is rank 3 -> 1/3
    assert compute_fit_features(below, job)["languages"] == pytest.approx(1 / 3)
    assert compute_fit_features(missing, job)["languages"] == 0.0


def test_location_remote_fit() -> None:
    remote_job = _job(remote_policy=RemotePolicy.REMOTE, country_iso2=["de"])
    assert (
        compute_fit_features(ProfileDoc(country_iso2=["us"]), remote_job)["location_remote"] == 1.0
    )

    onsite_job = _job(remote_policy=RemotePolicy.ONSITE, country_iso2=["de"])
    assert (
        compute_fit_features(ProfileDoc(country_iso2=["de"]), onsite_job)["location_remote"] == 1.0
    )
    assert (
        compute_fit_features(ProfileDoc(country_iso2=["us"]), onsite_job)["location_remote"] == 0.0
    )

    hybrid_job = _job(remote_policy=RemotePolicy.HYBRID, country_iso2=["de"])
    assert compute_fit_features(ProfileDoc(country_iso2=["us"], open_to_remote=True), hybrid_job)[
        "location_remote"
    ] == pytest.approx(0.5)


def test_education_fit_uses_education_order() -> None:
    job = _job(education_min=EducationLevel.BACHELOR)
    assert (
        compute_fit_features(ProfileDoc(education_level=EducationLevel.MASTER), job)["education"]
        == 1.0
    )
    # associate rank 2, bachelor rank 3 -> 2/3
    assert compute_fit_features(ProfileDoc(education_level=EducationLevel.ASSOCIATE), job)[
        "education"
    ] == pytest.approx(2 / 3)
    assert compute_fit_features(ProfileDoc(), job)["education"] == pytest.approx(0.5)


def test_salary_fit_ratio() -> None:
    job = _job(salary_max=100000.0, salary_min=80000.0)
    assert compute_fit_features(ProfileDoc(desired_salary_min=80000.0), job)["salary_fit"] == 1.0
    assert compute_fit_features(ProfileDoc(desired_salary_min=200000.0), job)[
        "salary_fit"
    ] == pytest.approx(0.5)
    assert compute_fit_features(ProfileDoc(), job)["salary_fit"] == pytest.approx(0.5)


def test_extractor_shape() -> None:
    profile = ProfileDoc(skills=["python"])
    jobs = [
        _job(cluster_id="a", title="Backend Engineer", description="python fastapi services"),
        _job(cluster_id="b", title="Data Scientist", description="machine learning models"),
        _job(cluster_id="c", title="Frontend Developer", description="react typescript apps"),
    ]
    extractor = TfidfStructuredExtractor()
    extractor.fit(profile, jobs)
    matrix = extractor.transform(jobs)

    word_cols = len(extractor._word.vocabulary_)  # noqa: SLF001 - shape assertion
    char_cols = len(extractor._char.vocabulary_)  # noqa: SLF001 - shape assertion
    assert matrix.shape == (3, word_cols + char_cols + len(FIT_FEATURE_NAMES))


def test_extractor_is_deterministic() -> None:
    profile = ProfileDoc(skills=["python", "sql"])
    jobs = [
        _job(cluster_id="a", title="Backend Engineer", description="python fastapi services"),
        _job(cluster_id="b", title="Data Scientist", description="machine learning models"),
    ]
    first = TfidfStructuredExtractor().fit(profile, jobs).transform(jobs)
    second = TfidfStructuredExtractor().fit(profile, jobs).transform(jobs)
    assert (first != second).nnz == 0


def test_fit_feature_vector_matches_named_order() -> None:
    profile = ProfileDoc(skills=["python"], years_experience=5.0)
    job = _job(skills=["python"], experience_min_years=3.0)
    named = compute_fit_features(profile, job)
    assert fit_feature_vector(profile, job) == [named[name] for name in FIT_FEATURE_NAMES]
