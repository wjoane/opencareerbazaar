from __future__ import annotations

from opencareerbazaar_normalization.config import FieldStrategy
from opencareerbazaar_normalization.extractors import ExtractorContext
from opencareerbazaar_normalization.extractors.jsonpath import JsonPathExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_simple_path() -> None:
    ext = JsonPathExtractor()
    res = ext.extract(
        FieldStrategy(strategy="jsonpath", path="raw.title"),
        _ctx({"title": "Senior Engineer"}),
    )
    assert res.found and res.raw_value == "Senior Engineer"
    assert res.source_path == "raw.title"
    assert res.strategy == "jsonpath"


def test_indexed_path() -> None:
    ext = JsonPathExtractor()
    res = ext.extract(
        FieldStrategy(strategy="jsonpath",
                      path="raw.compensation.compensationTiers[0].components[0].minValue"),
        _ctx({"compensation": {"compensationTiers": [
            {"components": [{"minValue": 120000}]}]}}),
    )
    assert res.found and res.raw_value == 120000


def test_missing_path_returns_not_found() -> None:
    ext = JsonPathExtractor()
    res = ext.extract(
        FieldStrategy(strategy="jsonpath", path="raw.salary.min"),
        _ctx({"title": "Engineer"}),
    )
    assert not res.found
    assert res.raw_value is None
    assert res.source_path == "raw.salary.min"


def test_missing_path_attribute_raises_validation_error() -> None:
    ext = JsonPathExtractor()
    res = ext.extract(
        FieldStrategy(strategy="jsonpath", path=None),
        _ctx({}),
    )
    assert not res.found
    assert res.error and "path" in res.error.lower()
