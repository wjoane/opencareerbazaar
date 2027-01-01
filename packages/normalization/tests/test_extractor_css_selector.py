from __future__ import annotations

from opencareerbazaar_normalization.config import FieldStrategy
from opencareerbazaar_normalization.extractors import ExtractorContext
from opencareerbazaar_normalization.extractors.css_selector import CssSelectorExtractor


def _ctx(html: str) -> ExtractorContext:
    raw = {"body_html": html}
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_selects_text() -> None:
    ext = CssSelectorExtractor()
    res = ext.extract(
        FieldStrategy(strategy="css_selector",
                      path="raw.body_html", value="li.location#text"),
        _ctx('<ul><li class="location">9000 - Gand</li></ul>'),
    )
    assert res.found and res.raw_value.strip() == "9000 - Gand"


def test_selects_attribute() -> None:
    ext = CssSelectorExtractor()
    res = ext.extract(
        FieldStrategy(strategy="css_selector",
                      path="raw.body_html", value="a.apply#attr:href"),
        _ctx('<a class="apply" href="https://x/apply">Apply</a>'),
    )
    assert res.found and res.raw_value == "https://x/apply"


def test_no_match() -> None:
    ext = CssSelectorExtractor()
    res = ext.extract(
        FieldStrategy(strategy="css_selector",
                      path="raw.body_html", value=".missing#text"),
        _ctx("<p>nothing here</p>"),
    )
    assert not res.found and res.raw_value is None
