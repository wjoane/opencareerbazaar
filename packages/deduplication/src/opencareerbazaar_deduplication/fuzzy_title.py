# packages/deduplication/src/opencareerbazaar_deduplication/fuzzy_title.py
"""Tier-4 fuzzy title comparison.

Thin adapter over ``opencareerbazaar_shared.fuzzy``.
"""

from __future__ import annotations

from opencareerbazaar_shared.fuzzy import FuzzyStringMatcher

_MATCHER = FuzzyStringMatcher()


def normalize_title(title: str) -> str:
    """Lowercase + fold accents + collapse whitespace + strip."""

    normalized: str = _MATCHER.normalize(title)
    return normalized


def title_fuzzy_ratio(left: str, right: str) -> int:
    """Return full-string normalized Levenshtein similarity (0-100)."""

    ratio: int = _MATCHER.similarity(left, right)
    return ratio
