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
# A URL path/identifier slug with no whitespace, path, query, fragment, or
# template-brace characters. Single source of truth for the ATS company-slug
# guard shared by the ingestion config materializer and the deduplication
# ATS registry, so the two can never drift.
URL_SAFE_SLUG_RE = re.compile(r"^[^\s/?#{}]+$")
# Horizontal whitespace inside a single line: space, tab, NBSP, ZWSP,
# line separator, paragraph separator. Matches the class the HTML
# extractors used; superset of the old string_cleanup class.
_INLINE_WS_RE = re.compile(r"[ \t\u00a0\u200b\u2028\u2029]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def collapse_whitespace(value: str) -> str:
    """Collapse every run of Unicode whitespace to one space and strip ends."""

    return _WS_RE.sub(" ", value).strip()


def repair_mojibake(value: str) -> str:
    """Undo UTF-8 text that was decoded as Latin-1 (``weâ\x80\x99re`` -> ``we’re``).

    Correct text is returned unchanged: it either contains characters outside
    Latin-1 or is not valid UTF-8 when encoded back.
    """

    try:
        return value.encode("latin-1").decode("utf-8")
    except UnicodeError:
        return value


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


_COMPANY_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)

# Trailing legal-form tokens dropped during company-identity matching.
_LEGAL_SUFFIXES = frozenset(
    {
        "inc",
        "incorporated",
        "llc",
        "llp",
        "ltd",
        "limited",
        "corp",
        "corporation",
        "co",
        "company",
        "gmbh",
        "ag",
        "sa",
        "nv",
        "bv",
        "oy",
        "ab",
        "as",
        "plc",
        "pty",
        "srl",
        "sarl",
        "sl",
        "kg",
        "ug",
        "kk",
        "pte",
        "spa",
    }
)


def is_url_safe_slug(value: str) -> bool:
    """True when ``value`` is a non-empty slug free of URL-structural chars."""
    return bool(URL_SAFE_SLUG_RE.match(value))


def normalize_company_name(value: str) -> str:
    """Canonicalize a company name for identity matching.

    Pipeline: strip -> lower -> fold accents -> remove dots (so dotted
    abbreviations like ``S.A`` collapse) -> strip remaining punctuation ->
    drop trailing legal suffixes -> collapse whitespace. Idempotent.
    Falls back to the pre-suffix form when stripping would empty the
    result (a company literally named "Limited"). Stdlib-only — never
    import rapidfuzz here.
    """

    text = strip_accents(value.strip().lower()).replace(".", "")
    text = _COMPANY_PUNCT_RE.sub(" ", text)
    tokens = text.split()
    stripped = list(tokens)
    while stripped and stripped[-1] in _LEGAL_SUFFIXES:
        stripped.pop()
    return " ".join(stripped or tokens)
