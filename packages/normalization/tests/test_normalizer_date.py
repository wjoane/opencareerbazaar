from __future__ import annotations

from datetime import datetime, timezone

import pytest

from jobfitengine_normalization.normalizers.date import normalize_date


def _utc(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("2026-04-26T16:36:05+07:00", datetime(2026, 4, 26, 9, 36, 5, tzinfo=timezone.utc)),
        ("2025-12-09T23:05:26.540+00:00", datetime(2025, 12, 9, 23, 5, 26, 540000, tzinfo=timezone.utc)),
        ("2026-05-06", _utc(2026, 5, 6)),
        ("Tue, 21 Apr 2026 08:16:20 GMT", _utc(2026, 4, 21, 8, 16, 20)),
        ("Thu, 14 May 2026 08:08:08 +0000", _utc(2026, 5, 14, 8, 8, 8)),
        (1776177179312, datetime(2026, 4, 14, 14, 32, 59, 312000, tzinfo=timezone.utc)),
        ("1776177179312", datetime(2026, 4, 14, 14, 32, 59, 312000, tzinfo=timezone.utc)),
    ],
)
def test_normalize_supported_formats(raw, expected) -> None:
    got = normalize_date(raw)
    assert got == expected
    assert got.tzinfo is timezone.utc


def test_french_locale_date() -> None:
    got = normalize_date("Créé le 16 mai 2026", locale_hint="fr")
    assert got == _utc(2026, 5, 16)


def test_unparseable_returns_none() -> None:
    assert normalize_date("circa Q2 2030") is None
    assert normalize_date(None) is None
    assert normalize_date("") is None
