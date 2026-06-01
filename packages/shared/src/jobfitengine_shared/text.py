"""Stdlib-only string normalization and whitespace helpers.

This module is the single home for the codebase's string-identity
normalization (``normalize_for_match``) and the multi-line whitespace
cleaners shared by the HTML/text extractors. It imports nothing beyond
the standard library, so importing it never pulls in rapidfuzz.
"""

from __future__ import annotations

import re
import unicodedata

_WS_RE = re.compile(r"\s+")
# Horizontal whitespace inside a single line: space, tab, NBSP, ZWSP,
# line separator, paragraph separator. Matches the class the HTML
# extractors used; superset of the old string_cleanup class.
_INLINE_WS_RE = re.compile(r"[ \t\u00a0\u200b\u2028\u2029]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def collapse_whitespace(value: str) -> str:
    """Collapse every run of Unicode whitespace to one space and strip ends."""

    return _WS_RE.sub(" ", value).strip()


def strip_accents(value: str) -> str:
    """Remove combining marks via NFKD decomposition (``Señor`` -> ``Senor``)."""

    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def collapse_inline_whitespace(text: str) -> str:
    """Collapse intra-line horizontal whitespace, preserving line breaks."""

    return "\n".join(_INLINE_WS_RE.sub(" ", line).strip() for line in text.split("\n"))


def collapse_blank_lines(text: str) -> str:
    """Cap runs of 3+ newlines at a single blank line."""

    return _BLANK_LINES_RE.sub("\n\n", text)


def normalize_for_match(
    value: str,
    *,
    case_sensitive: bool = False,
    fold_accents: bool = True,
    collapse_ws: bool = True,
) -> str:
    """Canonicalize a string for comparison or dictionary lookup.

    Order: strip -> lower (unless ``case_sensitive``) -> strip accents
    (unless disabled) -> collapse internal whitespace (unless disabled).
    Idempotent. With all defaults on and ASCII input this equals the
    legacy ``re.sub(r"\\s+", " ", value.strip().lower())`` behavior.
    """

    text = value.strip()
    if not case_sensitive:
        text = text.lower()
    if fold_accents:
        text = strip_accents(text)
    if collapse_ws:
        text = collapse_whitespace(text)
    return text
