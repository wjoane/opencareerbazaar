"""Tolerant extraction of a single JSON object from model output.

Models wrap JSON in ``` fences or surround it with prose. This scans for
balanced ``{...}`` spans left to right and returns the **first that parses** to a
JSON object, so a non-JSON ``{...}`` in prose before the real payload is skipped.
It does not disambiguate between two *valid* objects — the scaffold prompt
demands a single object, so the first parseable one is taken as the payload.
Never raises; returns ``None`` when no valid object is present.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any


def parse_json_object(text: str) -> dict[str, Any] | None:
    if not text:
        return None
    for span in _object_spans(text):
        try:
            parsed = json.loads(span)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _object_spans(text: str) -> Iterator[str]:
    """Yield each balanced top-level ``{...}`` span, left to right.

    Brace counting ignores braces inside double-quoted strings (with escape
    handling) so a ``{`` inside a value does not unbalance the scan. Yielding
    successive candidates lets the caller skip a stray ``{...}`` that precedes
    the real JSON object.
    """
    i = 0
    while True:
        start = text.find("{", i)
        if start == -1:
            return
        end = _balanced_end(text, start)
        if end is None:
            return
        yield text[start:end]
        i = end


def _balanced_end(text: str, start: int) -> int | None:
    """Return the index just past the ``}`` that closes ``text[start]``, or None."""
    depth = 0
    in_string = False
    escaped = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i + 1
    return None
