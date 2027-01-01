import pytest

from opencareerbazaar_normalization.normalizers.boolean import normalize_boolean


def test_boolean_handles_padding() -> None:
    assert normalize_boolean("  YES  ") is True


def test_boolean_handles_space_variant_of_not_offered() -> None:
    assert normalize_boolean("not offered") is False


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("true", True),
        ("True", True),
        ("YES", True),
        ("y", True),
        ("1", True),
        ("enabled", True),
        ("on", True),
        ("offered", True),
        ("false", False),
        ("no", False),
        ("0", False),
        ("disabled", False),
        ("off", False),
        ("not_offered", False),
        (True, True),
        (False, False),
        (1, True),
        (0, False),
        (None, None),
        ("maybe", None),
        ("", None),
    ],
)
def test_normalize_boolean(raw, expected) -> None:
    assert normalize_boolean(raw) is expected
