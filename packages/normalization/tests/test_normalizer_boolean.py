import pytest

from jobfitengine_normalization.normalizers.boolean import normalize_boolean


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("true", True), ("True", True), ("YES", True), ("y", True), ("1", True),
        ("enabled", True), ("on", True), ("offered", True),
        ("false", False), ("no", False), ("0", False), ("disabled", False),
        ("off", False), ("not_offered", False),
        (True, True), (False, False),
        (1, True), (0, False),
        (None, None), ("maybe", None), ("", None),
    ],
)
def test_normalize_boolean(raw, expected) -> None:
    assert normalize_boolean(raw) is expected
