from __future__ import annotations

from app.core.config import Settings


def test_fuzzy_defaults() -> None:
    s = Settings()
    assert s.fuzzy_title_threshold == 90
    assert s.fuzzy_enum_max_dist == 1
    assert s.fuzzy_min_length == 5


def test_fuzzy_env_override(monkeypatch) -> None:
    monkeypatch.setenv("FUZZY_TITLE_THRESHOLD", "85")
    monkeypatch.setenv("FUZZY_ENUM_MAX_DIST", "2")
    monkeypatch.setenv("FUZZY_MIN_LENGTH", "3")
    s = Settings()
    assert s.fuzzy_title_threshold == 85
    assert s.fuzzy_enum_max_dist == 2
    assert s.fuzzy_min_length == 3
