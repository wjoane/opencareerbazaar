# packages/deduplication/tests/test_fuzzy_title.py
"""Fuzzy title comparison for tier-4 matching."""

from __future__ import annotations

import pytest

from opencareerbazaar_deduplication.fuzzy_title import (
    normalize_title,
    title_fuzzy_ratio,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Senior Engineer", "senior engineer"),
        ("  Senior   Engineer  ", "senior engineer"),
        ("SENIOR\tENGINEER\n", "senior engineer"),
        ("", ""),
    ],
)
def test_normalize_title(raw: str, expected: str) -> None:
    assert normalize_title(raw) == expected


def test_title_fuzzy_ratio_exact_match() -> None:
    assert title_fuzzy_ratio("Senior Engineer", "Senior Engineer") == 100


def test_title_fuzzy_ratio_close_match() -> None:
    ratio = title_fuzzy_ratio("Senior Software Engineer", "Senior Software Enginer")
    assert ratio >= 95


def test_title_fuzzy_ratio_penalizes_different_suffix() -> None:
    ratio = title_fuzzy_ratio("Senior Software Engineer", "Senior Software Architect")
    assert ratio < 90


def test_title_fuzzy_ratio_distinct_titles() -> None:
    ratio = title_fuzzy_ratio("Senior Engineer", "Junior Designer")
    assert ratio < 75


def test_title_fuzzy_ratio_folds_accents() -> None:
    assert title_fuzzy_ratio("Señor Engineer", "Senor Engineer") == 100
