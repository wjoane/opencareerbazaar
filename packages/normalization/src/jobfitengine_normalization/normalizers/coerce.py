"""Pure coercers mapping extracted raw values to typed canonical values.

Every coercer returns the typed value or ``None`` and never raises, so
constructing the validated ``NormalizedJobVersion`` cannot fail on a bad
extracted value. Out-of-range / unknown-enum / unparseable inputs all collapse
to ``None`` (NULL over an ``unspecified`` sentinel).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any, Callable, TypeVar

import pycountry

from jobfitengine_shared.enums import (
    ContractTerm,
    EducationLevel,
    EmploymentType,
    RemotePolicy,
    Seniority,
    VisaSponsorship,
    WfaPolicy,
)

from ..transformers.string_cleanup import clean_string

Coercer = Callable[[Any], Any]
_E = TypeVar("_E", bound=StrEnum)

_TRUE = {"true", "yes", "y", "1", "t"}
_FALSE = {"false", "no", "n", "0", "f"}


def to_clean_str(value: Any) -> str | None:
    if value is None:
        return None
    return clean_string(value if isinstance(value, str) else str(value))


def to_iso639_1(value: Any) -> str | None:
    """Coerce a language name or code to a lowercase ISO 639-1 alpha-2 code.

    The ``language_of_listing`` column is ``VARCHAR(2)``, but the enhancement
    model often returns the language *name* (``"English"``). This resolves both
    names and codes to the canonical alpha-2 code (``"en"``), returning ``None``
    for anything that cannot — so the column is never overflowed (NULL over a
    too-long or unknown value).

    A two-letter input is matched exactly against the alpha-2 index, because
    ``pycountry``'s fuzzy ``lookup`` resolves a bare ``"en"`` to an unrelated
    language *named* "En" that carries no alpha-2 code.
    """
    if not isinstance(value, str):
        return None
    candidate = value.strip()
    if not candidate:
        return None
    if len(candidate) == 2:
        code = candidate.lower()
        return code if pycountry.languages.get(alpha_2=code) is not None else None
    try:
        language = pycountry.languages.lookup(candidate)
    except LookupError:
        return None
    alpha2 = getattr(language, "alpha_2", None)
    return alpha2.lower() if alpha2 else None


def make_enum_coercer(enum_cls: type[_E]) -> Coercer:
    members = {e.value for e in enum_cls}

    def _coerce(value: Any) -> _E | None:
        if isinstance(value, enum_cls):
            return value
        if isinstance(value, str) and value in members:
            return enum_cls(value)
        return None

    return _coerce


def to_int_in_range(lo: int, hi: int) -> Coercer:
    def _coerce(value: Any) -> int | None:
        if isinstance(value, bool):
            return None
        try:
            n = int(value)
        except (TypeError, ValueError):
            return None
        return n if lo <= n <= hi else None

    return _coerce


def to_decimal_in_range(lo: int, hi: int) -> Coercer:
    def _coerce(value: Any) -> Decimal | None:
        if isinstance(value, bool):
            return None
        try:
            d = Decimal(str(value))
        except (InvalidOperation, TypeError, ValueError):
            return None
        return d if Decimal(lo) <= d <= Decimal(hi) else None

    return _coerce


def to_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        s = value.strip().lower()
        if s in _TRUE:
            return True
        if s in _FALSE:
            return False
    return None


def to_str_list(value: Any) -> list[str] | None:
    if not isinstance(value, (list, tuple)):
        return None
    cleaned = [clean_string(v) for v in value if isinstance(v, str)]
    out = [v for v in cleaned if v]
    return out or None


CANONICAL_FIELD_COERCERS: dict[str, Coercer] = {
    "language_of_listing": to_iso639_1,
    "seniority": make_enum_coercer(Seniority),
    "work_from_anywhere": make_enum_coercer(WfaPolicy),
    "wfa_days_per_year": to_int_in_range(0, 366),
    "timezone_overlap_hours": to_int_in_range(0, 24),
    "relocation_offered": to_bool,
    "visa_sponsorship": make_enum_coercer(VisaSponsorship),
    "experience_min_years": to_decimal_in_range(0, 80),
    "experience_max_years": to_decimal_in_range(0, 80),
    "education_min": make_enum_coercer(EducationLevel),
    "skills": to_str_list,
}

# Superset used only by the post-normalization enhancement pipeline. It adds the
# fields whose canonical coercion otherwise lives inside NormalizationPipeline.
# _assemble (employment_type/contract_term/remote_policy enums, the clean_string
# text fields, and the salary booleans), so the enhancement step can fill any
# enhanceable column directly. CANONICAL_FIELD_COERCERS and normalization
# behavior are intentionally left untouched.
ENHANCEMENT_FIELD_COERCERS: dict[str, Coercer] = {
    **CANONICAL_FIELD_COERCERS,
    "employment_type": make_enum_coercer(EmploymentType),
    "contract_term": make_enum_coercer(ContractTerm),
    "remote_policy": make_enum_coercer(RemotePolicy),
    "category": to_clean_str,
    "job_team": to_clean_str,
    "job_department": to_clean_str,
    "skills_raw": to_clean_str,
    "salary_equity": to_bool,
    "salary_commission": to_bool,
}

__all__ = [
    "CANONICAL_FIELD_COERCERS",
    "ENHANCEMENT_FIELD_COERCERS",
    "Coercer",
    "make_enum_coercer",
    "to_bool",
    "to_clean_str",
    "to_decimal_in_range",
    "to_int_in_range",
    "to_iso639_1",
    "to_str_list",
]
