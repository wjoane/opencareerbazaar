"""Restricted JSON path extraction and field-map application.

The path syntax intentionally avoids full JSONPath. Supported forms:

  ``$``                 the value itself
  ``a.b.c``             nested dict access
  ``a[0].b``            list index access
  ``a.b[2].c[0]``       mixed dict + list access

Anything else is treated as an opaque key lookup at the current level.
Missing paths return ``None`` rather than raising; callers decide whether
``None`` is acceptable.
"""

from __future__ import annotations

import re
from typing import Any

_TOKEN_RE = re.compile(r"([^.\[\]]+)|\[(-?\d+)\]")


def _tokenize(path: str) -> list[str | int]:
    tokens: list[str | int] = []
    for match in _TOKEN_RE.finditer(path):
        key, index = match.groups()
        if key is not None:
            tokens.append(key)
        elif index is not None:
            tokens.append(int(index))
    return tokens


def extract(value: Any, path: str) -> Any:
    """Return the value at ``path`` inside ``value`` or ``None`` if missing."""

    if path in ("$", ""):
        return value
    current: Any = value
    for token in _tokenize(path):
        if current is None:
            return None
        if isinstance(token, int):
            if not isinstance(current, list):
                return None
            try:
                current = current[token]
            except IndexError:
                return None
        else:
            if not isinstance(current, dict):
                return None
            current = current.get(token)
    return current


FieldSpec = str | dict[str, Any]


def apply_field_map(
    source: Any,
    field_map: dict[str, FieldSpec],
) -> tuple[dict[str, Any], dict[str, str], bool]:
    """Apply ``field_map`` against ``source``.

    Each value in ``field_map`` is either a path string or a dict of the form
    ``{"literal": <value>}``. Returns:

      (raw, paths, partial)

    where ``paths`` records the path used per output key (for source_trace)
    and ``partial`` is True when any path-typed lookup resolved to ``None``.
    """

    raw: dict[str, Any] = {}
    paths: dict[str, str] = {}
    partial = False
    for key, spec in field_map.items():
        if isinstance(spec, dict):
            if "literal" in spec:
                raw[key] = spec["literal"]
                paths[key] = "<literal>"
                continue
            raise ValueError(f"Unsupported field-map dict for {key!r}: {spec!r}")
        if not isinstance(spec, str):
            raise TypeError(f"Field-map value for {key!r} must be str or dict, got {type(spec)!r}")
        value = extract(source, spec)
        raw[key] = value
        paths[key] = spec
        if value is None:
            partial = True
    return raw, paths, partial
