import pytest
from decimal import Decimal

from opencareerbazaar_shared.enums import EducationLevel, Seniority, WfaPolicy
from opencareerbazaar_normalization.normalizers.coerce import (
    CANONICAL_FIELD_COERCERS,
    make_enum_coercer,
    to_bool,
    to_clean_str,
    to_decimal_in_range,
    to_int_in_range,
    to_iso639_1,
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


def test_to_iso639_1_resolves_language_names():
    # The single-call enhancement model returns the language *name*; it must be
    # resolved to the ISO 639-1 alpha-2 code the String(2) column stores.
    assert to_iso639_1("English") == "en"
    assert to_iso639_1("French") == "fr"
    assert to_iso639_1("Dutch") == "nl"


def test_to_iso639_1_accepts_existing_alpha2_codes():
    # An exact alpha-2 match must win over pycountry's fuzzy lookup, which would
    # otherwise resolve 'en' to an unrelated language named "En" with no alpha_2.
    assert to_iso639_1("en") == "en"
    assert to_iso639_1("EN") == "en"
    assert to_iso639_1("fr") == "fr"


def test_to_iso639_1_rejects_non_languages_and_blanks():
    assert to_iso639_1("Canadian Ecosystems") is None
    assert to_iso639_1("xx") is None
    assert to_iso639_1("") is None
    assert to_iso639_1("   ") is None
    assert to_iso639_1(None) is None
    assert to_iso639_1(123) is None


def test_to_iso639_1_never_exceeds_two_chars():
    # Regression for StringDataRightTruncation on job_versions.language_of_listing
    # (VARCHAR(2)): every coerced value fits the column or is NULL.
    for value in ("English", "en", "Portuguese", "Canadian Ecosystems", "eng"):
        result = to_iso639_1(value)
        assert result is None or len(result) == 2


def test_language_of_listing_coercer_guards_the_column():
    coerce = CANONICAL_FIELD_COERCERS["language_of_listing"]
    assert coerce("English") == "en"
    assert coerce("Canadian Ecosystems") is None


def test_registry_covers_expected_fields():
    assert set(CANONICAL_FIELD_COERCERS) == {
        "language_of_listing",
        "seniority",
        "work_from_anywhere",
        "wfa_days_per_year",
        "timezone_overlap_hours",
        "relocation_offered",
        "visa_sponsorship",
        "experience_min_years",
        "experience_max_years",
        "education_min",
        "skills",
    }
    assert CANONICAL_FIELD_COERCERS["education_min"]("bachelor") is EducationLevel.BACHELOR
    assert CANONICAL_FIELD_COERCERS["seniority"]("senior") is Seniority.SENIOR


def test_enhancement_field_coercers_superset_of_canonical():
    from opencareerbazaar_normalization.normalizers.coerce import (
        CANONICAL_FIELD_COERCERS,
        ENHANCEMENT_FIELD_COERCERS,
    )

    # Superset: every canonical field is present.
    assert set(CANONICAL_FIELD_COERCERS).issubset(ENHANCEMENT_FIELD_COERCERS)
    # The _assemble-only fields are added.
    for f in (
        "employment_type",
        "contract_term",
        "remote_policy",
        "category",
        "job_team",
        "job_department",
        "skills_raw",
        "salary_equity",
        "salary_commission",
    ):
        assert f in ENHANCEMENT_FIELD_COERCERS


def test_enhancement_coercers_canonicalize_and_reject():
    from opencareerbazaar_shared.enums import EmploymentType, RemotePolicy
    from opencareerbazaar_normalization.normalizers.coerce import ENHANCEMENT_FIELD_COERCERS

    assert ENHANCEMENT_FIELD_COERCERS["employment_type"]("full_time") is EmploymentType.FULL_TIME
    assert ENHANCEMENT_FIELD_COERCERS["remote_policy"]("remote") is RemotePolicy.REMOTE
    # Refusal token / unknown value -> None (NULL over a sentinel).
    assert ENHANCEMENT_FIELD_COERCERS["remote_policy"]("cannot_determine") is None
    assert ENHANCEMENT_FIELD_COERCERS["salary_equity"]("yes") is True
    assert ENHANCEMENT_FIELD_COERCERS["category"]("  Sales  ") == "Sales"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "Customer Support, English, and Case Management",
            ["Customer Support", "English", "Case Management"],
        ),
        ("Python, Go and Rust", ["Python", "Go", "Rust"]),
        ("Facebook Paid Ads and Google Ads", ["Facebook Paid Ads", "Google Ads"]),
        ("Research and Development, Sales", ["Research and Development", "Sales"]),
        ("Data Engineering", ["Data Engineering"]),
        (["Python", " python ", "Docker"], ["Python", "Docker"]),
        ("  ", None),
        (None, None),
    ],
)
def test_to_skill_list(raw, expected):
    from opencareerbazaar_normalization.normalizers.coerce import to_skill_list

    assert to_skill_list(raw) == expected


@pytest.mark.parametrize(
    ("field", "raw", "expected"),
    [
        ("salary_currency", " eur ", "EUR"),
        ("salary_currency", "$", None),
        ("salary_currency", "XYZ", None),
        ("salary_min", "90k", None),
        ("salary_min", 0, None),
        ("salary_max", 10**12, None),
    ],
)
def test_salary_enhancement_coercers(field, raw, expected):
    from opencareerbazaar_normalization.normalizers.coerce import ENHANCEMENT_FIELD_COERCERS

    assert ENHANCEMENT_FIELD_COERCERS[field](raw) == expected


def test_to_language_list_keeps_known_languages_once():
    from opencareerbazaar_normalization.normalizers.coerce import to_language_list
    from opencareerbazaar_shared.enums import CefrLevel, LanguageRequirement

    result = to_language_list(
        [
            {"language": "English", "level": "B2", "requirement": "preferred"},
            {"language": "en", "level": "c2"},
            {"language": "fr", "level": "excellent"},
            {"language": "Klingonese"},
            {"level": "b2"},
            "German",
        ]
    )

    assert [(r.language_iso639_1, r.level, r.requirement) for r in result] == [
        ("en", CefrLevel.B2, LanguageRequirement.PREFERRED),
        ("fr", None, LanguageRequirement.REQUIRED),
    ]


@pytest.mark.parametrize("raw", [None, "English", [], [{"language": None}]])
def test_to_language_list_rejects_unusable_values(raw):
    from opencareerbazaar_normalization.normalizers.coerce import to_language_list

    assert to_language_list(raw) is None
