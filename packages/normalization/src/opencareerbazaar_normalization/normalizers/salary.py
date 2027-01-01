"""Salary normalizer.

Two entry points:

* ``normalize_salary_from_ashby_compensation`` - handles Ashby's
  nested ``compensation`` block with multi-currency tiers.
* ``normalize_salary_from_regex`` - handles raw min/max strings pulled
  out of free text by the regex extractor.

Output is a frozen dataclass that maps 1:1 to the flat salary_* columns
on ``job_versions`` plus the ``salary_tiers_raw`` JSONB.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from opencareerbazaar_shared.enums import SalaryPeriod
from opencareerbazaar_shared.logging import get_logger
from opencareerbazaar_shared.text import normalize_for_match

_log = get_logger("normalization")

_CURRENCY_SYMBOLS = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₹": "INR",
    "C$": "CAD",
    "A$": "AUD",
    "CHF": "CHF",
}
_PERIOD_HINTS = {
    "yearly": SalaryPeriod.YEARLY,
    "annual": SalaryPeriod.YEARLY,
    "year": SalaryPeriod.YEARLY,
    "1 year": SalaryPeriod.YEARLY,
    "monthly": SalaryPeriod.MONTHLY,
    "month": SalaryPeriod.MONTHLY,
    "weekly": SalaryPeriod.WEEKLY,
    "week": SalaryPeriod.WEEKLY,
    "daily": SalaryPeriod.DAILY,
    "day": SalaryPeriod.DAILY,
    "hourly": SalaryPeriod.HOURLY,
    "hour": SalaryPeriod.HOURLY,
    "/u": SalaryPeriod.HOURLY,
    "one_time": SalaryPeriod.ONE_TIME,
}


def _to_decimal(s: str | int | float | None) -> Decimal | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return Decimal(str(s))
    text = s.strip().replace(" ", "")
    if not text:
        return None
    text = (
        text.replace(",", ".")
        if text.count(",") == 1 and text.count(".") == 0
        else text.replace(",", "")
    )
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


@dataclass(frozen=True, slots=True)
class NormalizedSalary:
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    salary_equity: bool | None = None
    salary_commission: bool | None = None
    salary_tiers_raw: list[dict[str, Any]] | None = field(default=None, hash=False)


def _interval_to_period(interval: str | None) -> SalaryPeriod | None:
    if not interval:
        return None
    key = normalize_for_match(interval)
    return _PERIOD_HINTS.get(key) or _PERIOD_HINTS.get(key.replace(" ", "_"))


def normalize_salary_from_ashby_compensation(comp: dict[str, Any]) -> NormalizedSalary:
    tiers = comp.get("compensationTiers") or []
    summary = comp.get("summaryComponents") or []

    salary_summary = next(
        (c for c in summary if (c.get("compensationType") or "").lower() == "salary"),
        None,
    )
    has_equity = any(
        (c.get("compensationType") or "").lower().startswith("equity") for c in summary
    )
    has_commission = any((c.get("compensationType") or "").lower() == "commission" for c in summary)

    if salary_summary:
        result = NormalizedSalary(
            salary_min=_to_decimal(salary_summary.get("minValue")),
            salary_max=_to_decimal(salary_summary.get("maxValue")),
            salary_currency=(salary_summary.get("currencyCode") or "").upper() or None,
            salary_period=_interval_to_period(salary_summary.get("interval")),
            salary_equity=has_equity or None,
            salary_commission=has_commission or None,
            salary_tiers_raw=tiers or None,
        )
    else:
        result = NormalizedSalary(
            salary_equity=has_equity or None,
            salary_commission=has_commission or None,
            salary_tiers_raw=tiers or None,
        )
    _log.trace(
        "ashby salary normalized",
        min=str(result.salary_min),
        max=str(result.salary_max),
        currency=result.salary_currency,
        period=result.salary_period.value if result.salary_period else None,
    )
    return result


def normalize_salary_from_regex(
    *,
    raw_min: str | None = None,
    raw_max: str | None = None,
    currency_symbol: str | None = None,
    currency_code: str | None = None,
    period_hint: str | None = None,
) -> NormalizedSalary:
    currency = (currency_code or "").upper() or _CURRENCY_SYMBOLS.get(currency_symbol or "")
    period = _PERIOD_HINTS.get(normalize_for_match(period_hint)) if period_hint else None
    result = NormalizedSalary(
        salary_min=_to_decimal(raw_min),
        salary_max=_to_decimal(raw_max),
        salary_currency=currency or None,
        salary_period=period,
    )
    _log.trace(
        "regex salary normalized",
        raw_min=raw_min,
        raw_max=raw_max,
        min=str(result.salary_min),
        max=str(result.salary_max),
        currency=result.salary_currency,
        period=result.salary_period.value if result.salary_period else None,
    )
    return result
