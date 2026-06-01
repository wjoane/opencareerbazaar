from __future__ import annotations

import pytest

from jobfitengine_shared.text import (
    collapse_blank_lines,
    collapse_inline_whitespace,
    collapse_whitespace,
    normalize_for_match,
    strip_accents,
)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("  hello   world  ", "hello world"),
        ("a\t\tb", "a b"),
        ("a\n\nb", "a b"),
        ("", ""),
        ("   ", ""),
        ("single", "single"),
    ],
)
def test_collapse_whitespace(raw: str, expected: str) -> None:
    assert collapse_whitespace(raw) == expected


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Señor", "Senor"),
        ("café", "cafe"),
        ("naïve", "naive"),
        ("néerlandais", "neerlandais"),
        ("ascii", "ascii"),
        ("", ""),
    ],
)
def test_strip_accents(raw: str, expected: str) -> None:
    assert strip_accents(raw) == expected


def test_normalize_for_match_default_ascii_matches_legacy() -> None:
    assert normalize_for_match("  Senior   Engineer  ") == "senior engineer"


def test_normalize_for_match_folds_accents_by_default() -> None:
    assert normalize_for_match("Señor Architect") == "senor architect"


def test_normalize_for_match_is_idempotent() -> None:
    once = normalize_for_match("  Café   Manager  ")
    assert normalize_for_match(once) == once


def test_normalize_for_match_case_sensitive_keeps_case() -> None:
    assert normalize_for_match("Senior", case_sensitive=True) == "Senior"


def test_normalize_for_match_can_disable_accent_folding() -> None:
    assert normalize_for_match("café", fold_accents=False) == "café"


def test_normalize_for_match_can_disable_whitespace_collapse() -> None:
    assert normalize_for_match("a   b", collapse_ws=False) == "a   b"


def test_normalize_for_match_empty() -> None:
    assert normalize_for_match("") == ""
    assert normalize_for_match("   ") == ""


def test_collapse_inline_whitespace_preserves_newlines() -> None:
    assert collapse_inline_whitespace("a  b\n c   d ") == "a b\nc d"


def test_collapse_inline_whitespace_folds_special_spaces() -> None:
    # NBSP (U+00A0), ZWSP (U+200B), line sep (U+2028), para sep (U+2029).
    assert collapse_inline_whitespace("a b​c d e") == "a b c d e"


def test_collapse_blank_lines_caps_at_one_blank() -> None:
    assert collapse_blank_lines("a\n\n\n\nb") == "a\n\nb"
    assert collapse_blank_lines("a\n\nb") == "a\n\nb"
