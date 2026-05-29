# packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py
"""Tier-4 fuzzy title comparison.

Pure rapidfuzz normalized Levenshtein similarity over normalized
titles, with the threshold defaulted from spec §6.1 (90). The pure
helper lives here so the matcher tier in
``apps/api/services/deduplication/matchers.py`` can import it; tests
for the matcher itself cover the SQL integration.
"""

from __future__ import annotations

import re

from rapidfuzz.distance import Levenshtein

_WS_RE = re.compile(r"\s+")

DEFAULT_THRESHOLD = 90


def normalize_title(title: str) -> str:
    """Lowercase + collapse whitespace + strip.

    Reuses the same normalization as
    ``jobfitengine_normalization.fingerprint._norm`` for plain strings,
    so the fuzzy comparison and the strict/loose fingerprint operate on
    the same canonical form.
    """

    return _WS_RE.sub(" ", title.strip().lower())


def _ratio_from_normalized_titles(left: str, right: str) -> int:
    return int(round(100 * Levenshtein.normalized_similarity(left, right)))


def title_fuzzy_ratio(left: str, right: str) -> int:
    """Return full-string normalized Levenshtein similarity (0-100)."""

    return _ratio_from_normalized_titles(
        normalize_title(left),
        normalize_title(right),
    )


def title_fuzzy_match(
    left: str,
    right: str,
    *,
    threshold: int = DEFAULT_THRESHOLD,
) -> bool:
    """Return True if the two titles match within the threshold.

    Empty (or whitespace-only) titles never match, even against another
    empty title — otherwise every title-less job would cluster together.
    """

    norm_left = normalize_title(left)
    norm_right = normalize_title(right)
    if not norm_left or not norm_right:
        return False
    return _ratio_from_normalized_titles(norm_left, norm_right) >= threshold
