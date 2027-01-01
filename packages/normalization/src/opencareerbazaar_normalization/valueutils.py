"""Small value helpers shared across the normalization and enhancement stages.

Kept dependency-free so any stage can import them without reaching into another
stage's module internals.
"""

from __future__ import annotations

from typing import Any


def shorten(v: Any, limit: int = 200) -> Any:
    """Truncate over-long strings (for provenance metadata); pass non-strings through."""
    if isinstance(v, str) and len(v) > limit:
        return v[:limit] + "…"
    return v


def is_blank(v: Any) -> bool:
    """Return True for values that should be treated as a fall-through miss.

    Covers None, whitespace-only strings, and empty collections. Numeric
    falsy values like 0 and False are intentionally NOT blank: they are
    legitimate extracted values for fields like salary_min or
    relocation_offered.
    """
    if v is None:
        return True
    if isinstance(v, str) and not v.strip():
        return True
    if isinstance(v, (list, tuple, dict, set)) and len(v) == 0:
        return True
    return False


__all__ = ["is_blank", "shorten"]
