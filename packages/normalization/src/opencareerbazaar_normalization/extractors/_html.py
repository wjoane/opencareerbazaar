"""HTML preparation shared by the HTML -> text and HTML -> markdown extractors."""

from __future__ import annotations

import html as _html
import re

import bleach
from bs4 import BeautifulSoup
from opencareerbazaar_shared.text import repair_mojibake

_ALLOWED_TAGS = [
    "p",
    "br",
    "ul",
    "ol",
    "li",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "strong",
    "em",
    "b",
    "i",
    "u",
    "code",
    "pre",
    "blockquote",
    "a",
    "table",
    "thead",
    "tbody",
    "tr",
    "th",
    "td",
    "img",
]
_ALLOWED_ATTRS = {"a": ["href", "title"], "img": ["src", "alt", "title"]}
_DROP_TAGS = ("script", "style", "iframe", "object", "embed", "noscript")
_TAG_RE = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)
_ESCAPED_TAG_RE = re.compile(r"&lt;/?[a-z][a-z0-9]*(?:\s|/?&gt;)", re.IGNORECASE)


def _unescape_markup(html: str) -> str:
    """Decode a document whose markup was entity-escaped as a whole.

    Greenhouse returns ``&lt;p&gt;Hi&lt;/p&gt;``. A document that also contains
    real tags is left alone: there an escaped tag is text the author wrote.
    """
    if _ESCAPED_TAG_RE.search(html) and not _TAG_RE.search(html):
        return _html.unescape(html)
    return html


def sanitize_html(html: str) -> str:
    """Repair the text and markup encoding, then keep only harmless tags and attributes.

    Unsafe subtrees are removed before bleach runs, because
    ``bleach.clean(strip=True)`` would keep the text inside ``<script>``.
    """
    soup = BeautifulSoup(_unescape_markup(repair_mojibake(html)), "lxml")
    for tag in soup.find_all(_DROP_TAGS):
        tag.decompose()
    cleaned: str = bleach.clean(
        str(soup),
        tags=_ALLOWED_TAGS,
        attributes=_ALLOWED_ATTRS,
        strip=True,
    )
    return cleaned
