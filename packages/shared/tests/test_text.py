from __future__ import annotations

import pytest

from opencareerbazaar_shared.text import (
    collapse_blank_lines,
    collapse_inline_whitespace,
    collapse_whitespace,
    normalize_company_name,
    normalize_for_match,
    repair_mojibake,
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


def test_normalize_company_name_strips_legal_suffix():
    assert normalize_company_name("Acme, Inc.") == "acme"
    assert normalize_company_name("ACME GmbH") == "acme"
    assert normalize_company_name("Acme Co., Ltd.") == "acme"


def test_normalize_company_name_folds_accents_and_dots():
    assert normalize_company_name("Señor Tacos S.A.") == "senor tacos"


def test_normalize_company_name_plain_passthrough():
    assert normalize_company_name("Acme") == "acme"


def test_normalize_company_name_empty_guard():
    # Stripping the only token would empty the string -> keep it.
    assert normalize_company_name("Limited") == "limited"


def test_normalize_company_name_is_idempotent():
    once = normalize_company_name("Acme, Inc.")
    assert normalize_company_name(once) == once


# ``match_key`` is computed once and *stored*; existing rows keep their key until
# next resolved. A silent change to this output would therefore split new rows
# from old ones and degrade company dedup recall. This golden table pins the
# contract so any such change is deliberate and reviewed. Migration
# ``0007_company_match_keys`` snapshots the same logic and must stay in sync.
@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Acme, Inc.", "acme"),
        ("ACME GmbH", "acme"),
        ("Acme Co., Ltd.", "acme"),
        ("Señor Tacos S.A.", "senor tacos"),
        ("Acme Software Solutions", "acme software solutions"),
        ("Limited", "limited"),
        ("  Spaced   Out  Corp  ", "spaced out"),
        ("Foo & Bar, LLC", "foo bar"),
    ],
)
def test_normalize_company_name_golden(raw: str, expected: str) -> None:
    assert normalize_company_name(raw) == expected


@pytest.mark.parametrize("text", ["café", "we’re", "plain", "Ünïcode £5"])
def test_repair_mojibake_keeps_correct_text(text):
    assert repair_mojibake(text) == text


def test_repair_mojibake_decodes_utf8_read_as_latin1():
    assert repair_mojibake("caf\xc3\xa9 \xe2\x80\x93 bar") == "café – bar"
