# packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py
"""Tier-4 fuzzy title comparison.

Thin adapter over ``jobfitengine_shared.fuzzy``.
"""

from __future__ import annotations

from jobfitengine_shared.fuzzy import FuzzyStringMatcher

_MATCHER = FuzzyStringMatcher()


def normalize_title(title: str) -> str:
    """Lowercase + fold accents + collapse whitespace + strip."""

    normalized: str = _MATCHER.normalize(title)
    return normalized


def title_fuzzy_ratio(left: str, right: str) -> int:
    """Return full-string normalized Levenshtein similarity (0-100)."""

    ratio: int = _MATCHER.similarity(left, right)
    return ratio
