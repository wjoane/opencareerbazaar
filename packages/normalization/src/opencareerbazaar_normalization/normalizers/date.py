"""Date normalizer: convert anything date-shaped to a UTC ``datetime``.

Supports ISO 8601, RFC 2822 (RSS pubDate), epoch milliseconds, bare
ISO dates, and a French-locale form for the Actiris portal.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from dateutil import parser as _dateutil
from opencareerbazaar_shared.logging import get_logger

_log = get_logger("normalization")

_FR_MONTHS = {
    "janvier": "January",
    "février": "February",
    "fevrier": "February",
    "mars": "March",
    "avril": "April",
    "mai": "May",
    "juin": "June",
    "juillet": "July",
    "août": "August",
    "aout": "August",
    "septembre": "September",
    "octobre": "October",
    "novembre": "November",
    "décembre": "December",
    "decembre": "December",
}
_DOTTED_DAY_FIRST_RE = re.compile(r"\d{1,2}\.\d{1,2}\.\d{4}\b")
"""``31.12.2026``: the dotted form is always written day first."""

_FR_PREFIX_RE = re.compile(r"^\s*(?:cr[ée]{1,2}\s+le|publi[ée]\s+le)\s+", re.IGNORECASE)


def _coerce_epoch_ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc)


def _french_to_english(s: str) -> str:
    s = _FR_PREFIX_RE.sub("", s)
    for fr, en in _FR_MONTHS.items():
        s = re.sub(rf"\b{fr}\b", en, s, flags=re.IGNORECASE)
    return s


def _normalize_string_date(value: str, *, locale_hint: str | None = None) -> datetime | None:
    normalized_value = value.strip()
    if not normalized_value:
        return None

    if normalized_value.lstrip("-").isdigit() and len(normalized_value) >= 12:
        try:
            return _coerce_epoch_ms(int(normalized_value))
        except (ValueError, OSError):
            return None

    if locale_hint == "fr":
        normalized_value = _french_to_english(normalized_value)

    try:
        parsed: datetime = _dateutil.parse(
            normalized_value,
            fuzzy=True,
            dayfirst=_DOTTED_DAY_FIRST_RE.match(normalized_value) is not None,
        )
    except (ValueError, OverflowError, TypeError):
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def normalize_date(value: object, *, locale_hint: str | None = None) -> datetime | None:
    if value is None:
        return None

    input_repr = repr(value)[:80]
    normalized_date: datetime | None = None
    if isinstance(value, datetime):
        normalized_date = (
            value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
        )
    elif isinstance(value, int):
        normalized_date = _coerce_epoch_ms(value)
    elif isinstance(value, str):
        normalized_date = _normalize_string_date(value, locale_hint=locale_hint)
    if normalized_date is None:
        _log.trace("date parse failed", input=input_repr)
    else:
        _log.trace("date parsed", input=input_repr, output=normalized_date.isoformat())
    return normalized_date
