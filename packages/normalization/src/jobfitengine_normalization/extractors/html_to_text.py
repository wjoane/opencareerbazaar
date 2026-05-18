"""HTML -> plain text extractor.

Sanitizes the HTML first (drops <script>/<style>/<iframe>/<object>/
<embed>/<noscript>, strips event handlers via bleach), then extracts
visible text via BeautifulSoup and collapses whitespace. Output is
intended for the ``description_plain`` column when a portal exposes
only an HTML body.

Mirrors the structure of HtmlToMarkdownExtractor; the only difference
is the final conversion step.
"""

from __future__ import annotations

import re

import bleach
from bs4 import BeautifulSoup

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path

_ALLOWED_TAGS = [
    "p", "br", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "strong", "em", "b", "i", "u", "code", "pre", "blockquote", "a",
    "table", "thead", "tbody", "tr", "th", "td", "img",
]
_ALLOWED_ATTRS = {"a": ["href", "title"], "img": ["src", "alt", "title"]}
_DROP_TAGS = ("script", "style", "iframe", "object", "embed", "noscript")
_BLANK_LINES_RE = re.compile(r"\n{3,}")
_HORIZONTAL_WS_RE = re.compile(r"[ ​  \t ]+")


def _drop_unsafe_subtrees(html: str) -> str:
    """Remove the *contents* of unsafe tags before handing to bleach.

    ``bleach.clean(strip=True)`` would otherwise keep the text inside
    ``<script>``, which is undesirable when that text is e.g. ``alert(1)``.
    """

    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(_DROP_TAGS):
        tag.decompose()
    return str(soup)


def _to_plain_text(html: str) -> str:
    """Convert sanitized HTML to plain text with collapsed whitespace."""

    pruned = _drop_unsafe_subtrees(html)
    sanitized = bleach.clean(
        pruned, tags=_ALLOWED_TAGS, attributes=_ALLOWED_ATTRS, strip=True,
    )
    soup = BeautifulSoup(sanitized, "lxml")
    text = soup.get_text(separator=" ", strip=True)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(_HORIZONTAL_WS_RE.sub(" ", line).strip() for line in text.split("\n"))
    text = _BLANK_LINES_RE.sub("\n\n", text)
    return text.strip()


class HtmlToTextExtractor:
    name = "html_to_text"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="html_to_text strategy requires 'path'")
        html = _resolve_path(spec.path, ctx)
        if not isinstance(html, str) or not html.strip():
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        return ExtractionResult(
            found=True, raw_value=_to_plain_text(html), strategy=self.name,
            source_path=f"html_to_text:{spec.path}",
        )
