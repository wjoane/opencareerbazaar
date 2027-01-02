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

from bs4 import BeautifulSoup

from opencareerbazaar_shared.text import collapse_blank_lines, collapse_inline_whitespace

from ..config import FieldStrategy
from ._html import sanitize_html
from .base import ExtractionResult, ExtractorContext, _resolve_path


def _to_plain_text(html: str) -> str:
    """Convert sanitized HTML to plain text with collapsed whitespace."""

    soup = BeautifulSoup(sanitize_html(html), "lxml")
    text: str = soup.get_text(separator=" ", strip=True)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = collapse_inline_whitespace(text)
    text = collapse_blank_lines(text)
    return text.strip()


class HtmlToTextExtractor:
    name = "html_to_text"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(
                found=False, strategy=self.name, error="html_to_text strategy requires 'path'"
            )
        html = _resolve_path(spec.path, ctx)
        if not isinstance(html, str) or not html.strip():
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        return ExtractionResult(
            found=True,
            raw_value=_to_plain_text(html),
            strategy=self.name,
            source_path=f"html_to_text:{spec.path}",
        )
