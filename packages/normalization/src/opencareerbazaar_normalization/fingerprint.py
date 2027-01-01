"""Compute a stable sha256 fingerprint over the cross-portal identity fields.

The fingerprint is *not* the same as the upstream ``content_hash`` (which
covers the raw scrape). It's intended for future cross-portal dedup,
which is why we normalize case + whitespace + accents before hashing.
"""

from __future__ import annotations

import hashlib
from decimal import Decimal
from typing import Any

from opencareerbazaar_shared.text import normalize_for_match


def _norm(s: Any) -> str:
    if s is None:
        return ""
    if isinstance(s, Decimal):
        return format(s.normalize(), "f")
    normalized: str = normalize_for_match(str(s))
    return normalized


def compute_fingerprint(  # noqa: PLR0913
    *,
    title: str | None = None,
    company_name: str | None = None,
    primary_country: str | None = None,
    primary_city: str | None = None,
    salary_min: Decimal | int | None = None,
    salary_max: Decimal | int | None = None,
    salary_currency: str | None = None,
) -> str:
    parts = [
        _norm(title),
        _norm(company_name),
        _norm(primary_country),
        _norm(primary_city),
        _norm(salary_min),
        _norm(salary_max),
        _norm(salary_currency),
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def compute_loose_fingerprint(
    *,
    title: str | None = None,
    company_name: str | None = None,
    primary_country: str | None = None,
    primary_city: str | None = None,
) -> str:
    """Identity fingerprint that drops salary noise.

    Used by the tier-3 matcher in the deduplication component: when
    portals disagree on whether to publish the salary range, the strict
    fingerprint (computed above) splits otherwise-duplicate listings.
    The loose fingerprint covers only title + company + country + city,
    so it survives that disagreement.

    A short prefix (``loose:``) is mixed in before hashing so the loose
    and strict fingerprints can never accidentally collide even when
    every salary field is NULL on both sides.
    """

    parts = [
        "loose",
        _norm(title),
        _norm(company_name),
        _norm(primary_country),
        _norm(primary_city),
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"
