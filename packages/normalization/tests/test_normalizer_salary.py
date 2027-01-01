from __future__ import annotations

from decimal import Decimal

from opencareerbazaar_shared.enums import SalaryPeriod
from opencareerbazaar_normalization.normalizers.salary import (
    NormalizedSalary,
    normalize_salary_from_ashby_compensation,
    normalize_salary_from_regex,
)


def test_ashby_picks_primary_tier_and_preserves_full_tiers() -> None:
    comp = {
        "summaryComponents": [
            {
                "compensationType": "Salary",
                "interval": "1 YEAR",
                "currencyCode": "USD",
                "minValue": 120000,
                "maxValue": 165000,
            },
            {
                "compensationType": "Equity",
                "interval": "1 YEAR",
                "currencyCode": None,
                "minValue": None,
                "maxValue": None,
            },
            {
                "compensationType": "Commission",
                "interval": "1 YEAR",
                "currencyCode": "USD",
                "minValue": None,
                "maxValue": None,
            },
        ],
        "compensationTiers": [
            {
                "title": "USA",
                "components": [
                    {
                        "compensationType": "Salary",
                        "interval": "1 YEAR",
                        "currencyCode": "USD",
                        "minValue": 120000,
                        "maxValue": 165000,
                    },
                ],
            },
            {
                "title": "Canada",
                "components": [
                    {
                        "compensationType": "Salary",
                        "interval": "1 YEAR",
                        "currencyCode": "CAD",
                        "minValue": 132000,
                        "maxValue": 181500,
                    },
                ],
            },
        ],
    }
    got = normalize_salary_from_ashby_compensation(comp)
    assert got.salary_min == Decimal("120000")
    assert got.salary_max == Decimal("165000")
    assert got.salary_currency == "USD"
    assert got.salary_period == SalaryPeriod.YEARLY
    assert got.salary_equity is True
    assert got.salary_commission is True
    assert got.salary_tiers_raw == comp["compensationTiers"]


def test_regex_extraction_hourly_eu_locale() -> None:
    got = normalize_salary_from_regex(
        raw_min="18,68",
        currency_symbol="€",
        period_hint="hourly",
    )
    assert got.salary_min == Decimal("18.68")
    assert got.salary_max is None
    assert got.salary_currency == "EUR"
    assert got.salary_period == SalaryPeriod.HOURLY


def test_regex_extraction_us_range_yearly() -> None:
    got = normalize_salary_from_regex(
        raw_min="120000",
        raw_max="165000",
        currency_symbol="$",
        period_hint="yearly",
    )
    assert got.salary_min == Decimal("120000")
    assert got.salary_max == Decimal("165000")
    assert got.salary_currency == "USD"
    assert got.salary_period == SalaryPeriod.YEARLY


def test_ashby_with_no_salary_component_returns_empty() -> None:
    got = normalize_salary_from_ashby_compensation(
        {"summaryComponents": [], "compensationTiers": []}
    )
    assert got == NormalizedSalary()


def test_interval_with_extra_whitespace_resolves() -> None:
    got = normalize_salary_from_regex(raw_min="100", period_hint="  YEARLY  ")
    assert got.salary_period == SalaryPeriod.YEARLY


def test_ashby_interval_collapses_internal_whitespace() -> None:
    comp = {
        "summaryComponents": [
            {
                "compensationType": "Salary",
                "interval": "1   YEAR",
                "currencyCode": "USD",
                "minValue": 100,
                "maxValue": 200,
            },
        ],
        "compensationTiers": [],
    }
    got = normalize_salary_from_ashby_compensation(comp)
    assert got.salary_period == SalaryPeriod.YEARLY
