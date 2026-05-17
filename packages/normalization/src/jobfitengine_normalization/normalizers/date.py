"""Date normalizer: convert anything date-shaped to a UTC ``datetime``.

Supports ISO 8601, RFC 2822 (RSS pubDate), epoch milliseconds, bare
ISO dates, and a French-locale form for the Actiris portal.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from dateutil import parser as _dateutil

_FR_MONTHS = {
    "janvier": "January", "février": "February", "fevrier": "February",
    "mars": "March", "avril": "April", "mai": "May", "juin": "June",
    "juillet": "July", "août": "August", "aout": "August",
    "septembre": "September", "octobre": "October",
    "novembre": "November", "décembre": "December", "decembre": "December",
}
_FR_PREFIX_RE = re.compile(r"^\s*(?:cr[ée]{1,2}\s+le|publi[ée]\s+le)\s+", re.IGNORECASE)


def _coerce_epoch_ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc)


def _french_to_english(s: str) -> str:
    s = _FR_PREFIX_RE.sub("", s)
    for fr, en in _FR_MONTHS.items():
        s = re.sub(rf"\b{fr}\b", en, s, flags=re.IGNORECASE)
    return s


def normalize_date(value: object, *, locale_hint: str | None = None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, int):
        return _coerce_epoch_ms(value)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        if s.lstrip("-").isdigit() and len(s) >= 12:
            try:
                return _coerce_epoch_ms(int(s))
            except (ValueError, OSError):
                return None
        if locale_hint == "fr":
            s = _french_to_english(s)
        try:
            parsed = _dateutil.parse(s, fuzzy=False)
        except (ValueError, OverflowError, TypeError):
            return None
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None
