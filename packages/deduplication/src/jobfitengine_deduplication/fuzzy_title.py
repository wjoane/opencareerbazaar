# packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py
"""Tier-4 fuzzy title comparison.

Thin adapter over ``jobfitengine_shared.fuzzy``.
"""

from __future__ import annotations

from jobfitengine_shared.fuzzy import (
    TITLE_FUZZY_CONFIG,
    FuzzyStringMatcher,
)

_MATCHER = FuzzyStringMatcher(TITLE_FUZZY_CONFIG)


def normalize_title(title: str) -> str:
    """Lowercase + fold accents + collapse whitespace + strip."""

    return _MATCHER.normalize(title)


def title_fuzzy_ratio(left: str, right: str) -> int:
    """Return full-string normalized Levenshtein similarity (0-100)."""

    return _MATCHER.similarity(left, right)
