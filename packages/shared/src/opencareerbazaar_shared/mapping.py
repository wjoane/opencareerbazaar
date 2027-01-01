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
from collections.abc import Iterable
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


def join_values(values: Iterable[Any], separator: str) -> str | None:
    """Join the usable values into one string, or ``None`` when there are none.

    Lists are flattened. ``None`` and blank strings are skipped, and booleans
    are written as in JSON.
    """

    parts: list[str] = []
    for value in values:
        for item in value if isinstance(value, list) else [value]:
            if item is None:
                continue
            text = str(item).lower() if isinstance(item, bool) else str(item)
            if text.strip():
                parts.append(text)
    return separator.join(parts) or None


def _resolve(source: Any, spec: FieldSpec) -> Any:
    """Evaluate one field spec against ``source``."""

    if isinstance(spec, str):
        return extract(source, spec)
    if "literal" in spec:
        return spec["literal"]
    if "join" not in spec:
        raise ValueError(f"Unsupported field-map dict: {spec!r}")
    items = extract(source, spec["each"]) if "each" in spec else [source]
    if not isinstance(items, list):
        return None
    return join_values(
        (_resolve(item, part) for item in items for part in spec["join"]),
        spec.get("separator", ""),
    )


def apply_field_map(
    source: Any,
    field_map: dict[str, FieldSpec],
) -> tuple[dict[str, Any], dict[str, str], bool]:
    """Apply ``field_map`` against ``source``.

    Each value in ``field_map`` is one of:

    * a path string;
    * ``{"literal": <value>}``;
    * ``{"join": [<spec>, ...], "separator": ""}``, which joins several specs
      into one string. With ``"each": <path>`` the specs are evaluated for every
      item of the list at that path.

    Returns:

      (raw, paths, partial)

    where ``paths`` records the source per output key (for source_trace)
    and ``partial`` is True when any lookup resolved to ``None``.
    """

    raw: dict[str, Any] = {}
    paths: dict[str, str] = {}
    for key, spec in field_map.items():
        if not isinstance(spec, (str, dict)):
            raise TypeError(f"Field-map value for {key!r} must be str or dict, got {type(spec)!r}")
        raw[key] = _resolve(source, spec)
        if isinstance(spec, str):
            paths[key] = spec
        else:
            paths[key] = "<literal>" if "literal" in spec else "<join>"
    partial = any(raw[key] is None and paths[key] != "<literal>" for key in raw)
    return raw, paths, partial
