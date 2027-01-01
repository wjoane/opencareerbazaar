from __future__ import annotations

from opencareerbazaar_normalization.config import FieldStrategy
from opencareerbazaar_normalization.extractors import ExtractorContext
from opencareerbazaar_normalization.extractors.heuristic import HeuristicExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_first_email() -> None:
    ext = HeuristicExtractor()
    res = ext.extract(
        FieldStrategy(strategy="heuristic", path="raw.body_text",
                      value="first_email"),
        _ctx({"body_text": "Contact us at jobs@example.com or hello@x.io"}),
    )
    assert res.found and res.raw_value == "jobs@example.com"


def test_first_external_url() -> None:
    ext = HeuristicExtractor()
    res = ext.extract(
        FieldStrategy(strategy="heuristic", path="raw.body_text",
                      value="first_url"),
        _ctx({"body_text": "Apply: https://x.com/apply now"}),
    )
    assert res.found and res.raw_value == "https://x.com/apply"


def test_unknown_heuristic_returns_error() -> None:
    ext = HeuristicExtractor()
    res = ext.extract(
        FieldStrategy(strategy="heuristic", path="raw.body_text", value="psychic"),
        _ctx({"body_text": "anything"}),
    )
    assert not res.found and res.error and "psychic" in res.error
