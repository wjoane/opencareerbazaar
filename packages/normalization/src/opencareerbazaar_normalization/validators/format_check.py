"""Format validation helpers used by the pipeline before persisting."""

from __future__ import annotations

import re
from urllib.parse import urlparse

import pycountry

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


def is_iso_currency(v: str | None) -> bool:
    if not v or len(v) != 3:
        return False
    try:
        return pycountry.currencies.lookup(v.upper()) is not None
    except LookupError:
        return False


def is_iso_country(v: str | None) -> bool:
    if not v or len(v) != 2:
        return False
    try:
        return pycountry.countries.lookup(v.upper()) is not None
    except LookupError:
        return False


def is_iso_language(v: str | None) -> bool:
    if not v or len(v) != 2:
        return False
    try:
        return pycountry.languages.lookup(v.lower()) is not None
    except LookupError:
        return False


def is_valid_url(v: str | None) -> bool:
    if not v:
        return False
    parsed = urlparse(v)
    return bool(parsed.scheme in {"http", "https"} and parsed.netloc)


def is_valid_email(v: str | None) -> bool:
    return bool(v and _EMAIL_RE.match(v))
