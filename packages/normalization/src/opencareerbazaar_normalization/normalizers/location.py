"""Location normalizer: parse free-text location strings to ``NormalizedLocation`` rows.

Handles:

* "Anywhere in the World" / "Worldwide" / "Remote" -> single row, all geo NULL.
* "City, ST" -> US heuristic (ST is a 2-letter state code).
* "City, Country" / "City, Region, Country" -> city plus country.
* "Country1, Country2, Country3" -> one row per country (Remotive style).
* "Remote - US" -> one row with country_iso2 inferred.
* "Paris, France; Berlin, Germany" -> one row per place.
* "9000 - Gand" (Actiris) -> city with country from ``country_hint``.
"""

from __future__ import annotations

import re

import pycountry
from opencareerbazaar_shared.logging import get_logger

from ..contracts import NormalizedLocation

_log = get_logger("normalization")

_US_STATES = {
    "AL",
    "AK",
    "AZ",
    "AR",
    "CA",
    "CO",
    "CT",
    "DE",
    "FL",
    "GA",
    "HI",
    "ID",
    "IL",
    "IN",
    "IA",
    "KS",
    "KY",
    "LA",
    "ME",
    "MD",
    "MA",
    "MI",
    "MN",
    "MS",
    "MO",
    "MT",
    "NE",
    "NV",
    "NH",
    "NJ",
    "NM",
    "NY",
    "NC",
    "ND",
    "OH",
    "OK",
    "OR",
    "PA",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VT",
    "VA",
    "WA",
    "WV",
    "WI",
    "WY",
    "DC",
}
_ANYWHERE_RE = re.compile(
    r"^\s*(anywhere(?:\s+in\s+the\s+world)?|worldwide|remote\s*-\s*worldwide|global)\s*$",
    re.IGNORECASE,
)
_REMOTE_PREFIX_RE = re.compile(r"^\s*remote(?:\s*[-–(]\s*|\s+)", re.IGNORECASE)
_QUALIFIER_RE = re.compile(r"\s*(?:\(remote\)|\bremote|\bonly)\s*$", re.IGNORECASE)
"""Wording around a place, as in "US Only", "Argentina Remote" and "United States (Remote)"."""

_POSTAL_PREFIX_RE = re.compile(r"^\s*\d{4,5}\s*[-–]\s*(.+)$")


_COUNTRY_ALIASES = {
    "uk": "GB",
    "south korea": "KR",
    "turkey": "TR",
    "sverige": "SE",
    "norge": "NO",
    "danmark": "DK",
}
"""Common names pycountry does not know, including those our Nordic sources use."""

_COUNTRIES_LISTED_BY_STATE = ("US", "CA", "AU")
_WORK_MODES = frozenset({"remote", "hybrid", "onsite", "on-site"})


def _lookup_country(name: str) -> str | None:
    alias = _COUNTRY_ALIASES.get(name.strip().lower())
    if alias is not None:
        return alias
    try:
        country = pycountry.countries.lookup(name.strip())
    except LookupError:
        return None
    return country.alpha_2


def _normalize_remote_location(text: str) -> list[NormalizedLocation] | None:
    remote_match = _REMOTE_PREFIX_RE.match(text)
    if remote_match is None:
        return None

    rest = text[remote_match.end() :].strip(" )")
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

    return [
        NormalizedLocation(
            raw_text=text,
            country_iso2=country_hint,
            city=postal_match.group(1).strip(),
            is_primary=True,
        )
    ]


def _normalize_us_city_state(
    text: str,
    parts: list[str],
) -> list[NormalizedLocation] | None:
    if len(parts) != 2 or len(parts[1]) != 2 or parts[1].upper() not in _US_STATES:
        return None

    return [
        NormalizedLocation(
            raw_text=text,
            country_iso2="US",
            region=parts[1].upper(),
            city=parts[0],
            is_primary=True,
        )
    ]


def _is_state(name: str, country: str) -> bool:
    return country in _COUNTRIES_LISTED_BY_STATE and any(
        subdivision.country_code == country and subdivision.name.lower() == name.lower()
        for subdivision in pycountry.subdivisions
    )


def _normalize_city_country(text: str, parts: list[str]) -> list[NormalizedLocation] | None:
    """Parse one place that ends in its country, such as "Lyon, France"."""
    if len(parts) not in (2, 3) or parts[0].lower() in _WORK_MODES:
        return None
    country = _lookup_country(parts[-1])
    if country is None or _lookup_country(parts[0]) is not None:
        return None
    city: str | None = parts[0]
    region = parts[1] if len(parts) == 3 else None
    if region is None and _is_state(parts[0], country):
        city, region = None, parts[0]
    return [
        NormalizedLocation(
            raw_text=text,
            country_iso2=country,
            region=region,
            city=city,
            is_primary=True,
        )
    ]


def _normalize_city_state_name(text: str, parts: list[str]) -> list[NormalizedLocation] | None:
    """Parse a city and a full state name without a country, such as "Fort Worth, Texas"."""
    if len(parts) != 2:
        return None
    for country in _COUNTRIES_LISTED_BY_STATE:
        if _is_state(parts[1], country):
            return [
                NormalizedLocation(
                    raw_text=text,
                    country_iso2=country,
                    region=parts[1],
                    city=parts[0],
                    is_primary=True,
                )
            ]
    return None


def _normalize_country_list(text: str, parts: list[str]) -> list[NormalizedLocation]:
    """Return one location per distinct country named; the first one is primary."""
    countries: dict[str, str] = {}
    for part in parts:
        country = _lookup_country(part)
        if country is not None:
            countries.setdefault(country, part)
    return [
        NormalizedLocation(
            raw_text=text if index == 0 else part,
            country_iso2=country,
            is_primary=index == 0,
        )
        for index, (country, part) in enumerate(countries.items())
    ]


def _normalize_place(text: str, country_hint: str | None) -> list[NormalizedLocation]:
    if _ANYWHERE_RE.match(text):
        return []
    known_format = _normalize_remote_location(text) or _normalize_postal_location(
        text, country_hint=country_hint
    )
    if known_format is not None:
        return known_format
    parts = [part.strip() for part in _QUALIFIER_RE.sub("", text).split(",") if part.strip()]
    return (
        _normalize_us_city_state(text, parts)
        or _normalize_city_country(text, parts)
        or _normalize_city_state_name(text, parts)
        or _normalize_country_list(text, parts)
    )


def _is_resolved(location: NormalizedLocation) -> bool:
    return location.country_iso2 is not None or location.city is not None


def normalize_locations(
    raw: str | None,
    *,
    country_hint: str | None = None,
) -> list[NormalizedLocation]:
    """Return the distinct places in ``raw``, the first one being primary.

    Semicolons separate places. Text without a recognizable place gives one row
    that only carries the text.
    """
    text = (raw or "").strip()
    if not text:
        return []

    places: dict[tuple[str | None, str | None, str | None], NormalizedLocation] = {}
    for segment in filter(None, (part.strip() for part in text.split(";"))):
        for location in filter(_is_resolved, _normalize_place(segment, country_hint)):
            key = (location.country_iso2, location.region, location.city)
            places.setdefault(key, location)
    result = [
        location.model_copy(update={"is_primary": index == 0})
        for index, location in enumerate(places.values())
    ] or [NormalizedLocation(raw_text=text, is_primary=True)]
    _log.trace(
        "locations parsed",
        raw=text[:80],
        count=len(result),
        result=[f"{loc.country_iso2}:{loc.city}" for loc in result],
    )
    return result
