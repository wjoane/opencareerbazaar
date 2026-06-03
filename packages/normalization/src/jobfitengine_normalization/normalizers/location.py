"""Location normalizer: parse free-text location strings to ``NormalizedLocation`` rows.

Handles:

* "Anywhere in the World" / "Worldwide" / "Remote" -> single row, all geo NULL.
* "City, ST" -> US heuristic (ST is a 2-letter state code).
* "Country1, Country2, Country3" -> one row per country (Remotive style).
* "Remote - US" -> one row with country_iso2 inferred.
* "9000 - Gand" (Actiris) -> city with country from ``country_hint``.
"""

from __future__ import annotations

import re

import pycountry
from jobfitengine_shared.logging import get_logger

_log = get_logger("normalization", "general")

from ..contracts import NormalizedLocation

_US_STATES = {
    "AL","AK","AZ","AR","CA","CO","CT","DE","FL","GA","HI","ID","IL","IN","IA","KS",
    "KY","LA","ME","MD","MA","MI","MN","MS","MO","MT","NE","NV","NH","NJ","NM","NY",
    "NC","ND","OH","OK","OR","PA","RI","SC","SD","TN","TX","UT","VT","VA","WA","WV","WI","WY","DC",
}
_ANYWHERE_RE = re.compile(
    r"^\s*(anywhere(?:\s+in\s+the\s+world)?|worldwide|remote\s*-\s*worldwide|global)\s*$",
    re.IGNORECASE,
)
_REMOTE_PREFIX_RE = re.compile(r"^\s*remote(?:\s*-\s*|\s+)", re.IGNORECASE)
_POSTAL_PREFIX_RE = re.compile(r"^\s*\d{4,5}\s*[-–]\s*(.+)$")


def _lookup_country(name: str) -> str | None:
    try:
        country = pycountry.countries.lookup(name.strip())
    except LookupError:
        return None
    return country.alpha_2


def _normalize_remote_location(text: str) -> list[NormalizedLocation] | None:
    remote_match = _REMOTE_PREFIX_RE.match(text)
    if remote_match is None:
        return None

    rest = text[remote_match.end():].strip()
    country = _lookup_country(rest) if rest else None
    return [NormalizedLocation(raw_text=text, country_iso2=country, is_primary=True)]


def _normalize_postal_location(
    text: str,
    *,
    country_hint: str | None,
) -> list[NormalizedLocation] | None:
    postal_match = _POSTAL_PREFIX_RE.match(text)
    if postal_match is None:
        return None

    return [NormalizedLocation(
        raw_text=text,
        country_iso2=country_hint,
        city=postal_match.group(1).strip(),
        is_primary=True,
    )]


def _normalize_us_city_state(
    text: str,
    parts: list[str],
) -> list[NormalizedLocation] | None:
    if len(parts) != 2 or len(parts[1]) != 2 or parts[1].upper() not in _US_STATES:
        return None

    return [NormalizedLocation(
        raw_text=text,
        country_iso2="US",
        region=parts[1].upper(),
        city=parts[0],
        is_primary=True,
    )]


def _normalize_country_list(text: str, parts: list[str]) -> list[NormalizedLocation]:
    locations: list[NormalizedLocation] = []
    for idx, part in enumerate(parts):
        country = _lookup_country(part)
        if country:
            locations.append(NormalizedLocation(
                raw_text=text if idx == 0 else part,
                country_iso2=country,
                is_primary=(idx == 0),
            ))
    return locations


def normalize_locations(
    raw: str | None, *, country_hint: str | None = None,
) -> list[NormalizedLocation]:
    if raw is None:
        return []
    text = raw.strip()
    if not text:
        return []

    result = [NormalizedLocation(raw_text=text, is_primary=True)]
    if not _ANYWHERE_RE.match(text):
        remote_location = _normalize_remote_location(text)
        if remote_location is not None:
            result = remote_location
        else:
            postal_location = _normalize_postal_location(text, country_hint=country_hint)
            if postal_location is not None:
                result = postal_location
            else:
                parts = [part.strip() for part in text.split(",") if part.strip()]
                us_location = _normalize_us_city_state(text, parts)
                if us_location is not None:
                    result = us_location
                else:
                    country_locations = _normalize_country_list(text, parts)
                    if country_locations:
                        result = country_locations
    _log.trace(
        "locations parsed",
        raw=raw[:80],
        count=len(result),
        result=[f"{loc.country_iso2}:{loc.city}" for loc in result],
    )
    return result
