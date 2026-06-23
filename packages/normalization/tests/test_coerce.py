from decimal import Decimal

from jobfitengine_shared.enums import EducationLevel, Seniority, WfaPolicy
from jobfitengine_normalization.normalizers.coerce import (
    CANONICAL_FIELD_COERCERS,
    make_enum_coercer,
    to_bool,
    to_clean_str,
    to_decimal_in_range,
    to_int_in_range,
    to_str_list,
)


def test_enum_coercer_known_and_unknown():
    coerce = make_enum_coercer(WfaPolicy)
    assert coerce("unlimited") is WfaPolicy.UNLIMITED
    assert coerce("nope") is None
    assert coerce(WfaPolicy.NONE) is WfaPolicy.NONE
    assert coerce(None) is None


def test_int_in_range():
    coerce = to_int_in_range(0, 366)
    assert coerce("30") == 30
    assert coerce(400) is None
    assert coerce(-1) is None
    assert coerce("x") is None
    assert coerce(True) is None  # bools are not ints here


def test_decimal_in_range():
    coerce = to_decimal_in_range(0, 80)
    assert coerce("5.5") == Decimal("5.5")
    assert coerce("100") is None
    assert coerce("abc") is None


def test_to_bool():
    assert to_bool("yes") is True
    assert to_bool("False") is False
    assert to_bool(True) is True
    assert to_bool("maybe") is None


def test_to_str_list():
    assert to_str_list(["a", " b ", "", 3]) == ["a", "b"]
    assert to_str_list("a,b") is None
    assert to_str_list([]) is None


def test_to_clean_str():
    assert to_clean_str("  hi  ") == "hi"
    assert to_clean_str(None) is None


def test_registry_covers_expected_fields():
    assert set(CANONICAL_FIELD_COERCERS) == {
        "language_of_listing", "seniority", "work_from_anywhere", "wfa_days_per_year",
        "timezone_overlap_hours", "relocation_offered", "visa_sponsorship",
        "experience_min_years", "experience_max_years", "education_min", "skills",
    }
    assert CANONICAL_FIELD_COERCERS["education_min"]("bachelor") is EducationLevel.BACHELOR
    assert CANONICAL_FIELD_COERCERS["seniority"]("senior") is Seniority.SENIOR


def test_enhancement_field_coercers_superset_of_canonical():
    from jobfitengine_normalization.normalizers.coerce import (
        CANONICAL_FIELD_COERCERS,
        ENHANCEMENT_FIELD_COERCERS,
    )

    # Superset: every canonical field is present.
    assert set(CANONICAL_FIELD_COERCERS).issubset(ENHANCEMENT_FIELD_COERCERS)
    # The _assemble-only fields are added.
    for f in (
        "employment_type", "contract_term", "remote_policy",
        "category", "job_team", "job_department", "skills_raw",
        "salary_equity", "salary_commission",
    ):
        assert f in ENHANCEMENT_FIELD_COERCERS


def test_enhancement_coercers_canonicalize_and_reject():
    from jobfitengine_shared.enums import EmploymentType, RemotePolicy
    from jobfitengine_normalization.normalizers.coerce import ENHANCEMENT_FIELD_COERCERS

    assert ENHANCEMENT_FIELD_COERCERS["employment_type"]("full_time") is EmploymentType.FULL_TIME
    assert ENHANCEMENT_FIELD_COERCERS["remote_policy"]("remote") is RemotePolicy.REMOTE
    # Refusal token / unknown value -> None (NULL over a sentinel).
    assert ENHANCEMENT_FIELD_COERCERS["remote_policy"]("cannot_determine") is None
    assert ENHANCEMENT_FIELD_COERCERS["salary_equity"]("yes") is True
    assert ENHANCEMENT_FIELD_COERCERS["category"]("  Sales  ") == "Sales"
