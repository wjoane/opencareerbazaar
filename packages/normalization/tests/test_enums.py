"""All enums exist, mirror Postgres values, and have NO unspecified sentinel."""

from __future__ import annotations

import pytest

from jobfitengine_normalization import enums


@pytest.mark.parametrize(
    "enum_cls, expected_values",
    [
        (enums.JobStatus,           {"draft", "active", "possibly_inactive", "inactive", "closed"}),
        (enums.NormalizationStatus, {"pending", "completed", "failed"}),
        (enums.EmploymentType,      {"full_time", "part_time", "contract", "internship",
                                     "temporary", "freelance", "volunteer"}),
        (enums.ContractTerm,        {"permanent", "fixed_term", "temporary",
                                     "seasonal", "apprenticeship"}),
        (enums.Seniority,           {"intern", "junior", "mid", "senior", "lead",
                                     "principal", "staff", "director", "executive"}),
        (enums.RemotePolicy,        {"remote", "hybrid", "onsite"}),
        (enums.WfaPolicy,           {"none", "unlimited", "capped"}),
        (enums.VisaSponsorship,     {"offered", "not_offered", "case_by_case"}),
        (enums.SalaryPeriod,        {"yearly", "monthly", "weekly", "daily", "hourly", "one_time"}),
        (enums.EducationLevel,      {"none", "high_school", "associate",
                                     "bachelor", "master", "phd"}),
        (enums.CefrLevel,           {"a1", "a2", "b1", "b2", "c1", "c2", "native"}),
        (enums.LanguageRequirement, {"required", "preferred", "nice_to_have"}),
        (enums.CompanySize,         {"1-10", "11-50", "51-200", "201-500",
                                     "501-1000", "1001-5000", "5001+"}),
        (enums.CompanyType,         {"startup", "scaleup", "enterprise", "agency",
                                     "non_profit", "government", "educational"}),
        (enums.ExtractionStrategy,  {"jsonpath", "jmespath", "html_to_markdown", "html_to_text", "regex",
                                     "css_selector", "xpath", "enum_mapping",
                                     "heuristic", "llm", "literal"}),
        (enums.ValidationStatus,    {"valid", "invalid", "missing", "skipped"}),
    ],
)
def test_enum_values(enum_cls: type, expected_values: set[str]) -> None:
    assert {member.value for member in enum_cls} == expected_values


@pytest.mark.parametrize(
    "enum_cls",
    [
        enums.JobStatus, enums.NormalizationStatus, enums.EmploymentType,
        enums.ContractTerm, enums.Seniority, enums.RemotePolicy,
        enums.VisaSponsorship, enums.SalaryPeriod, enums.EducationLevel,
        enums.CefrLevel, enums.LanguageRequirement, enums.CompanySize,
        enums.CompanyType, enums.ExtractionStrategy, enums.ValidationStatus,
    ],
)
def test_no_unspecified_sentinel(enum_cls: type) -> None:
    forbidden = {"unspecified", "unknown"}
    assert not {m.value for m in enum_cls} & forbidden, (
        f"{enum_cls.__name__} must not contain a sentinel value; use NULL instead"
    )


def test_html_to_text_strategy_present() -> None:
    from jobfitengine_normalization.enums import ExtractionStrategy

    assert ExtractionStrategy.HTML_TO_TEXT.value == "html_to_text"
