from __future__ import annotations

from opencareerbazaar_normalization.extractors.base import ExtractorContext, _resolve_path


def test_extractor_context_extracted_defaults_to_empty_dict() -> None:
    ctx = ExtractorContext(raw={}, envelope={"raw": {}})
    assert ctx.extracted == {}


def test_extractor_context_extracted_accepts_initial_value() -> None:
    ctx = ExtractorContext(
        raw={},
        envelope={"raw": {}},
        extracted={"title": "Senior Engineer"},
    )
    assert ctx.extracted["title"] == "Senior Engineer"


def test_resolve_path_envelope_passthrough() -> None:
    ctx = ExtractorContext(raw={"title": "Eng"}, envelope={"raw": {"title": "Eng"}})
    assert _resolve_path("raw.title", ctx) == "Eng"


def test_resolve_path_extracted_simple() -> None:
    ctx = ExtractorContext(
        raw={},
        envelope={"raw": {}},
        extracted={"description_plain": "hello"},
    )
    assert _resolve_path("extracted.description_plain", ctx) == "hello"


def test_resolve_path_extracted_nested() -> None:
    ctx = ExtractorContext(
        raw={},
        envelope={"raw": {}},
        extracted={"salary_ashby": {"currency": "EUR"}},
    )
    assert _resolve_path("extracted.salary_ashby.currency", ctx) == "EUR"


def test_resolve_path_extracted_missing_returns_none() -> None:
    ctx = ExtractorContext(raw={}, envelope={"raw": {}}, extracted={})
    assert _resolve_path("extracted.nope", ctx) is None


def test_resolve_path_extracted_missing_nested_returns_none() -> None:
    ctx = ExtractorContext(
        raw={},
        envelope={"raw": {}},
        extracted={"salary_ashby": {"currency": "EUR"}},
    )
    assert _resolve_path("extracted.salary_ashby.period", ctx) is None


def test_resolve_path_extracted_empty_suffix_returns_none() -> None:
    ctx = ExtractorContext(raw={}, envelope={"raw": {}}, extracted={"x": 1})
    assert _resolve_path("extracted.", ctx) is None


def test_resolve_path_extracted_traverses_through_non_dict_returns_none() -> None:
    ctx = ExtractorContext(
        raw={},
        envelope={"raw": {}},
        extracted={"x": "not-a-dict"},
    )
    assert _resolve_path("extracted.x.y", ctx) is None


def test_regex_reads_from_extracted_field() -> None:
    from opencareerbazaar_normalization.config import FieldStrategy
    from opencareerbazaar_normalization.extractors.regex import RegexExtractor

    ctx = ExtractorContext(
        raw={},
        envelope={"raw": {}},
        extracted={"description_plain": "salary: $45000 per year"},
    )
    res = RegexExtractor().extract(
        FieldStrategy(
            strategy="regex",
            path="extracted.description_plain",
            pattern=r"salary[:\s]+\$?([0-9,]+)",
        ),
        ctx,
    )
    assert res.found
    assert res.raw_value == "45000"
    assert "extracted.description_plain" in res.source_path
