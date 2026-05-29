# packages/deduplication/tests/test_fuzzy_title.py
"""Fuzzy title comparison for tier-4 matching."""

from __future__ import annotations

import pytest

from jobfitengine_deduplication.fuzzy_title import (
    normalize_title,
    title_fuzzy_match,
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


def test_title_fuzzy_match_default_threshold() -> None:
    # Default threshold from spec is 90.
    assert title_fuzzy_match("Senior Engineer", "Senior Engineer") is True
    assert title_fuzzy_match("Senior Software Engineer", "Senior Software Architect") is False
    assert title_fuzzy_match("Senior Engineer", "Junior Designer") is False


def test_title_fuzzy_match_custom_threshold() -> None:
    assert title_fuzzy_match("Senior Engineer", "Senior Engr", threshold=70) is True
    assert title_fuzzy_match("Senior Engineer", "Senior Engr", threshold=100) is False


def test_title_fuzzy_match_empty_strings() -> None:
    # Two empty titles should NOT be considered a fuzzy match — that
    # would cluster every "title-less" job together.
    assert title_fuzzy_match("", "") is False
    assert title_fuzzy_match("Senior Engineer", "") is False
