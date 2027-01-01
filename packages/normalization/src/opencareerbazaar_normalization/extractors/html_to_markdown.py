"""HTML -> markdown extractor.

Sanitizes the HTML first (drops <script>/<style>/<iframe>, strips event
handlers), then converts to markdown via ``markdownify``, then collapses
whitespace. Output is intended for the ``description_markdown`` column.
"""

from __future__ import annotations

import re

from markdownify import markdownify as _md

from opencareerbazaar_shared.text import collapse_blank_lines, collapse_inline_whitespace

from ..config import FieldStrategy
from ._html import sanitize_html
from .base import ExtractionResult, ExtractorContext, _resolve_path

_WHITESPACE_RE = re.compile(r"[ \t]+\n")


def _clean(html: str) -> str:
    md: str = _md(sanitize_html(html), heading_style="ATX")
    md = md.replace("\r\n", "\n").replace("\r", "\n")
    md = collapse_inline_whitespace(md)
    md = _WHITESPACE_RE.sub("\n", md)
    md = collapse_blank_lines(md)
    return md.strip()


class HtmlToMarkdownExtractor:
    name = "html_to_markdown"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(
                found=False, strategy=self.name, error="html_to_markdown strategy requires 'path'"
            )
        html = _resolve_path(spec.path, ctx)
        if not isinstance(html, str) or not html.strip():
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        return ExtractionResult(
            found=True,
            raw_value=_clean(html),
            strategy=self.name,
            source_path=f"html_to_markdown:{spec.path}",
        )
