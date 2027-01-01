from __future__ import annotations

from opencareerbazaar_normalization.config import FieldStrategy
from opencareerbazaar_normalization.extractors import ExtractorContext
from opencareerbazaar_normalization.extractors.html_to_markdown import HtmlToMarkdownExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_converts_basic_html() -> None:
    ext = HtmlToMarkdownExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_markdown", path="raw.description_html"),
        _ctx({"description_html": "<h3>About</h3><ul><li>fast</li><li>fun</li></ul>"}),
    )
    assert res.found
    assert "About" in res.raw_value
    assert "- fast" in res.raw_value or "* fast" in res.raw_value


def test_sanitizes_scripts_and_iframes() -> None:
    ext = HtmlToMarkdownExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_markdown", path="raw.description_html"),
        _ctx({"description_html": "<p>safe</p><script>alert(1)</script>"
                                 "<iframe src='x'></iframe>"}),
    )
    assert res.found
    assert "alert" not in res.raw_value
    assert "iframe" not in res.raw_value


def test_collapses_whitespace_and_decodes_entities() -> None:
    ext = HtmlToMarkdownExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_markdown", path="raw.description_html"),
        _ctx({"description_html": "<p>hello&nbsp;world\n\n\n  extra</p>"}),
    )
    assert res.found
    assert "hello world" in res.raw_value
    assert "\n\n\n" not in res.raw_value
