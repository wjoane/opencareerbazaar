"""Compute a stable sha256 fingerprint over the cross-portal identity fields.

The fingerprint is *not* the same as the upstream ``content_hash`` (which
covers the raw scrape). It's intended for future cross-portal dedup,
which is why we normalize case + whitespace before hashing.
"""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal
from typing import Any


def _norm(s: Any) -> str:
    if s is None:
        return ""
    if isinstance(s, Decimal):
        return format(s.normalize(), "f")
    text = str(s).strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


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
        _norm(title), _norm(company_name),
        _norm(primary_country), _norm(primary_city),
        _norm(salary_min), _norm(salary_max), _norm(salary_currency),
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"
