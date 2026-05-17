"""Boolean normalizer: maps loose source strings to True / False / None."""

from __future__ import annotations

_TRUE = {"true", "yes", "y", "1", "on", "enabled", "offered", "available"}
_FALSE = {"false", "no", "n", "0", "off", "disabled", "not_offered", "unavailable"}


def normalize_boolean(value: object) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in _TRUE:
            return True
        if v in _FALSE:
            return False
    return None
