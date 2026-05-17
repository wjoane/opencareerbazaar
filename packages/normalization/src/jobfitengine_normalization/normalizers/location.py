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


def normalize_locations(
    raw: str | None, *, country_hint: str | None = None,
) -> list[NormalizedLocation]:
    if raw is None:
        return []
    text = raw.strip()
    if not text:
        return []

    if _ANYWHERE_RE.match(text):
        return [NormalizedLocation(raw_text=text, is_primary=True)]

    remote_match = _REMOTE_PREFIX_RE.match(text)
    if remote_match:
        rest = text[remote_match.end():].strip()
        if not rest:
            return [NormalizedLocation(raw_text=text, is_primary=True)]
        country = _lookup_country(rest)
        return [NormalizedLocation(
            raw_text=text, country_iso2=country, is_primary=True,
        )]

    postal_match = _POSTAL_PREFIX_RE.match(text)
    if postal_match:
        city = postal_match.group(1).strip()
        return [NormalizedLocation(
            raw_text=text, country_iso2=country_hint, city=city, is_primary=True,
        )]

    parts = [p.strip() for p in text.split(",") if p.strip()]

    if len(parts) == 2 and len(parts[1]) == 2 and parts[1].upper() in _US_STATES:
        return [NormalizedLocation(
            raw_text=text, country_iso2="US",
            region=parts[1].upper(), city=parts[0], is_primary=True,
        )]

    locs: list[NormalizedLocation] = []
    for idx, part in enumerate(parts):
        country = _lookup_country(part)
        if country:
            locs.append(NormalizedLocation(
                raw_text=text if idx == 0 else part,
                country_iso2=country,
                is_primary=(idx == 0),
            ))

    if locs:
        return locs

    return [NormalizedLocation(raw_text=text, is_primary=True)]
