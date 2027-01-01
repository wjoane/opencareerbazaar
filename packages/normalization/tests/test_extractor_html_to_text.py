from __future__ import annotations

from opencareerbazaar_normalization.config import FieldStrategy
from opencareerbazaar_normalization.extractors import ExtractorContext
from opencareerbazaar_normalization.extractors.html_to_text import HtmlToTextExtractor


def _ctx(raw: dict | None = None, extracted: dict | None = None) -> ExtractorContext:
    return ExtractorContext(
        raw=raw or {},
        envelope={"raw": raw or {}},
        extracted=extracted or {},
    )


def test_converts_basic_html_to_plain_text() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.description_html"),
        _ctx({"description_html": "<h3>About</h3><ul><li>fast</li><li>fun</li></ul>"}),
    )
    assert res.found
    assert "About" in res.raw_value
    assert "fast" in res.raw_value
    assert "fun" in res.raw_value
    assert "<" not in res.raw_value
    assert ">" not in res.raw_value


def test_strips_script_and_style_contents() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.description_html"),
        _ctx(
            {"description_html": "<p>safe</p><script>alert(1)</script><style>p{color:red}</style>"}
        ),
    )
    assert res.found
    assert "safe" in res.raw_value
    assert "alert" not in res.raw_value
    assert "color" not in res.raw_value


def test_collapses_whitespace() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.description_html"),
        _ctx({"description_html": "<p>hello&nbsp;world</p>\n\n\n<p>  extra  </p>"}),
    )
    assert res.found
    assert "hello world" in res.raw_value
    assert "\n\n\n" not in res.raw_value
    assert "  " not in res.raw_value


def test_returns_not_found_when_path_missing() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.missing"),
        _ctx({}),
    )
    assert not res.found


def test_returns_not_found_when_value_is_not_a_string() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="raw.description_html"),
        _ctx({"description_html": ["not", "a", "string"]}),
    )
    assert not res.found


def test_requires_path() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path=None),
        _ctx({}),
    )
    assert not res.found
    assert res.error and "path" in res.error.lower()


def test_reads_from_extracted_field() -> None:
    ext = HtmlToTextExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_text", path="extracted.description_html"),
        _ctx(extracted={"description_html": "<p>derived</p>"}),
    )
    assert res.found
    assert "derived" in res.raw_value
    assert res.source_path and "extracted.description_html" in res.source_path


def test_pipeline_knows_html_to_text_strategy() -> None:
    from opencareerbazaar_normalization import NormalizationPipeline

    pipeline = NormalizationPipeline(normalizer_version="0.1.0")
    assert "html_to_text" in pipeline._strategies
    assert pipeline._strategies["html_to_text"].name == "html_to_text"


def _plain(html: str) -> str:
    return (
        HtmlToTextExtractor()
        .extract(FieldStrategy(strategy="html_to_text", path="raw.body"), _ctx({"body": html}))
        .raw_value
    )


def test_decodes_markup_that_was_escaped_as_a_whole() -> None:
    assert _plain("&lt;p class=&quot;a&quot;&gt;Hi &amp;amp; bye&lt;/p&gt;") == "Hi & bye"


def test_escaped_script_is_still_removed() -> None:
    assert _plain("&lt;p&gt;Hi&lt;/p&gt;&lt;script&gt;alert(1)&lt;/script&gt;") == "Hi"


def test_escaped_tag_inside_real_markup_stays_text() -> None:
    assert _plain("<p>Know the &lt;div&gt; tag</p>") == "Know the <div> tag"


def test_repairs_text_decoded_with_the_wrong_charset() -> None:
    assert _plain("<p>we\xe2\x80\x99re caf\xc3\xa9</p>") == "we\u2019re caf\u00e9"
