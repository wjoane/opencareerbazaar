"""HTML -> markdown extractor.

Sanitizes the HTML first (drops <script>/<style>/<iframe>, strips event
handlers), then converts to markdown via ``markdownify``, then collapses
whitespace. Output is intended for the ``description_markdown`` column.
"""

from __future__ import annotations

import re

import bleach
from bs4 import BeautifulSoup
from markdownify import markdownify as _md

from jobfitengine_shared.text import collapse_blank_lines, collapse_inline_whitespace

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path

_ALLOWED_TAGS = [
    "p", "br", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "strong", "em", "b", "i", "u", "code", "pre", "blockquote", "a",
    "table", "thead", "tbody", "tr", "th", "td", "img",
]
_ALLOWED_ATTRS = {"a": ["href", "title"], "img": ["src", "alt", "title"]}
_DROP_TAGS = ("script", "style", "iframe", "object", "embed", "noscript")
_WHITESPACE_RE = re.compile(r"[ \t]+\n")


def _drop_unsafe_subtrees(html: str) -> str:
    """Remove the *contents* of unsafe tags before handing to bleach.

    ``bleach.clean(strip=True)`` would otherwise keep the text inside
    ``<script>``, which is undesirable when that text is e.g. ``alert(1)``.
    """

    soup = BeautifulSoup(html, "lxml")
    for tag in soup.find_all(_DROP_TAGS):
        tag.decompose()
    return str(soup)


def _clean(html: str) -> str:
    pruned = _drop_unsafe_subtrees(html)
    sanitized = bleach.clean(
        pruned, tags=_ALLOWED_TAGS, attributes=_ALLOWED_ATTRS, strip=True,
    )
    md: str = _md(sanitized, heading_style="ATX")
    md = md.replace("\r\n", "\n").replace("\r", "\n")
    md = collapse_inline_whitespace(md)
    md = _WHITESPACE_RE.sub("\n", md)
    md = collapse_blank_lines(md)
    return md.strip()


class HtmlToMarkdownExtractor:
    name = "html_to_markdown"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="html_to_markdown strategy requires 'path'")
        html = _resolve_path(spec.path, ctx)
        if not isinstance(html, str) or not html.strip():
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        return ExtractionResult(
            found=True, raw_value=_clean(html), strategy=self.name,
            source_path=f"html_to_markdown:{spec.path}",
        )
