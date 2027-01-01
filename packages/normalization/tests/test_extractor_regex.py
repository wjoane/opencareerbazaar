from __future__ import annotations

from opencareerbazaar_normalization.config import FieldStrategy
from opencareerbazaar_normalization.extractors import ExtractorContext
from opencareerbazaar_normalization.extractors.regex import RegexExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_extracts_first_match() -> None:
    ext = RegexExtractor()
    res = ext.extract(
        FieldStrategy(strategy="regex", path="raw.body_text",
                      pattern=r"€\s*([\d.,]+)\s*/\s*u"),
        _ctx({"body_text": "Een loon vanaf €18,68/u + 11% ploegenpremie."}),
    )
    assert res.found
    assert res.raw_value == "18,68"
    assert "regex:" in (res.source_path or "")


def test_no_match_not_found() -> None:
    ext = RegexExtractor()
    res = ext.extract(
        FieldStrategy(strategy="regex", path="raw.body_text", pattern=r"\$\d+"),
        _ctx({"body_text": "no salary here"}),
    )
    assert not res.found and res.raw_value is None


def test_missing_pattern_returns_error() -> None:
    ext = RegexExtractor()
    res = ext.extract(
        FieldStrategy(strategy="regex", path="raw.body_text"),
        _ctx({"body_text": "x"}),
    )
    assert not res.found and res.error and "pattern" in res.error.lower()
