"""Value-set and sentinel tests for the canonical job-domain enums."""

from __future__ import annotations

import pytest

from opencareerbazaar_shared import enums

DOMAIN_ENUMS = [
    enums.JobStatus,
    enums.EmploymentType,
    enums.ContractTerm,
    enums.Seniority,
    enums.RemotePolicy,
    enums.WfaPolicy,
    enums.VisaSponsorship,
    enums.SalaryPeriod,
    enums.EducationLevel,
    enums.CefrLevel,
    enums.LanguageRequirement,
    enums.CompanySize,
    enums.CompanyType,
]


@pytest.mark.parametrize(
    ("enum_cls", "expected_values"),
    [
        (enums.JobStatus, {"draft", "active", "possibly_inactive", "inactive", "closed"}),
        (
            enums.EmploymentType,
            {
                "full_time",
                "part_time",
                "contract",
                "internship",
                "temporary",
                "freelance",
                "volunteer",
            },
        ),
        (
            enums.ContractTerm,
            {"permanent", "fixed_term", "temporary", "seasonal", "apprenticeship"},
        ),
        (
            enums.Seniority,
            {
                "intern",
                "junior",
                "mid",
                "senior",
                "lead",
                "principal",
                "staff",
                "director",
                "executive",
            },
        ),
        (enums.RemotePolicy, {"remote", "hybrid", "onsite"}),
        (enums.WfaPolicy, {"none", "unlimited", "capped"}),
        (enums.VisaSponsorship, {"offered", "not_offered", "case_by_case"}),
        (enums.SalaryPeriod, {"yearly", "monthly", "weekly", "daily", "hourly", "one_time"}),
        (enums.EducationLevel, {"none", "high_school", "associate", "bachelor", "master", "phd"}),
        (enums.CefrLevel, {"a1", "a2", "b1", "b2", "c1", "c2", "native"}),
        (enums.LanguageRequirement, {"required", "preferred", "nice_to_have"}),
        (
            enums.CompanySize,
            {"1-10", "11-50", "51-200", "201-500", "501-1000", "1001-5000", "5001+"},
        ),
        (
            enums.CompanyType,
            {
                "startup",
                "scaleup",
                "enterprise",
                "agency",
                "non_profit",
                "government",
                "educational",
            },
        ),
    ],
)
def test_enum_values(enum_cls: type, expected_values: set[str]) -> None:
    assert {member.value for member in enum_cls} == expected_values


@pytest.mark.parametrize("enum_cls", DOMAIN_ENUMS)
def test_no_unspecified_sentinel(enum_cls: type) -> None:
    forbidden = {"unspecified", "unknown"}
    assert not {m.value for m in enum_cls} & forbidden, (
        f"{enum_cls.__name__} must not contain a sentinel value; use NULL instead"
    )


def test_cefr_order_is_ascending_and_complete() -> None:
    assert enums.CEFR_ORDER == (
        enums.CefrLevel.A1,
        enums.CefrLevel.A2,
        enums.CefrLevel.B1,
        enums.CefrLevel.B2,
        enums.CefrLevel.C1,
        enums.CefrLevel.C2,
        enums.CefrLevel.NATIVE,
    )
    assert set(enums.CEFR_ORDER) == set(enums.CefrLevel)


def test_education_order_is_ascending_and_complete() -> None:
    assert enums.EDUCATION_ORDER == (
        enums.EducationLevel.NONE,
        enums.EducationLevel.HIGH_SCHOOL,
        enums.EducationLevel.ASSOCIATE,
        enums.EducationLevel.BACHELOR,
        enums.EducationLevel.MASTER,
        enums.EducationLevel.PHD,
    )
    assert set(enums.EDUCATION_ORDER) == set(enums.EducationLevel)
