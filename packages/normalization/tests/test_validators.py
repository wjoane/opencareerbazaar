from __future__ import annotations

import pytest

from opencareerbazaar_normalization.validators import is_iso_currency, is_valid_url
from opencareerbazaar_normalization.validators.format_check import (
    is_iso_country,
    is_iso_language,
    is_valid_email,
)
from opencareerbazaar_normalization.validators.range_check import salary_in_range


@pytest.mark.parametrize(
    "v, ok",
    [
        ("USD", True),
        ("EUR", True),
        ("usd", True),
        ("US", False),
        ("USDX", False),
        ("", False),
        (None, False),
    ],
)
def test_iso_currency(v, ok) -> None:
    assert is_iso_currency(v) is ok


@pytest.mark.parametrize(
    "v, ok",
    [
        ("US", True),
        ("us", True),
        ("BE", True),
        ("USA", False),
        ("X", False),
        (None, False),
    ],
)
def test_iso_country(v, ok) -> None:
    assert is_iso_country(v) is ok


@pytest.mark.parametrize(
    "v, ok",
    [
        ("en", True),
        ("FR", True),
        ("eng", False),
        ("xx", False),
        (None, False),
    ],
)
def test_iso_language(v, ok) -> None:
    assert is_iso_language(v) is ok


def test_valid_url() -> None:
    assert is_valid_url("https://x.com/apply") is True
    assert is_valid_url("not-a-url") is False
    assert is_valid_url(None) is False


def test_valid_email() -> None:
    assert is_valid_email("jobs@example.com") is True
    assert is_valid_email("not-an-email") is False


def test_salary_in_range() -> None:
    assert salary_in_range(0, 100_000) is True
    assert salary_in_range(50_000, 100_000) is True
    assert salary_in_range(150_000, 100_000) is False
    assert salary_in_range(-1, 100_000) is False
