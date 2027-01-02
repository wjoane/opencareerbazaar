from __future__ import annotations

from opencareerbazaar_normalization import NormalizationPipeline
from opencareerbazaar_normalization.config import FieldMappingConfig, FieldStrategy
from opencareerbazaar_normalization.extractors import ExtractionResult
from opencareerbazaar_normalization.pipeline import _classify, _is_blank


def test_is_blank_none() -> None:
    assert _is_blank(None) is True


def test_is_blank_empty_string() -> None:
    assert _is_blank("") is True


def test_is_blank_whitespace_only_string() -> None:
    assert _is_blank("   \t\n  ") is True


def test_is_blank_empty_list() -> None:
    assert _is_blank([]) is True


def test_is_blank_empty_dict() -> None:
    assert _is_blank({}) is True


def test_is_blank_empty_tuple() -> None:
    assert _is_blank(()) is True


def test_is_blank_empty_set() -> None:
    assert _is_blank(set()) is True


def test_is_blank_non_empty_string() -> None:
    assert _is_blank("x") is False


def test_is_blank_non_empty_list() -> None:
    assert _is_blank(["a"]) is False


def test_is_blank_zero() -> None:
    assert _is_blank(0) is False  # 0 is a valid extracted value


def test_is_blank_false() -> None:
    assert _is_blank(False) is False  # False is a valid extracted value


def test_classify_ok() -> None:
    res = ExtractionResult(found=True, raw_value="hello", strategy="regex")
    assert _classify(res) == "ok"


def test_classify_miss() -> None:
    res = ExtractionResult(found=False, strategy="regex")
    assert _classify(res) == "miss"


def test_classify_blank_string() -> None:
    res = ExtractionResult(found=True, raw_value="", strategy="jsonpath")
    assert _classify(res) == "blank"


def test_classify_blank_list() -> None:
    res = ExtractionResult(found=True, raw_value=[], strategy="css_selector")
    assert _classify(res) == "blank"


def test_classify_error() -> None:
    res = ExtractionResult(found=False, strategy="regex", error="path did not resolve to a string")
    assert _classify(res) == "error"


def test_classify_ok_with_zero() -> None:
    res = ExtractionResult(found=True, raw_value=0, strategy="jsonpath")
    assert _classify(res) == "ok"


def test_classify_ok_with_false() -> None:
    res = ExtractionResult(found=True, raw_value=False, strategy="jsonpath")
    assert _classify(res) == "ok"


def test_classify_error_takes_precedence_over_found_true() -> None:
    res = ExtractionResult(
        found=True,
        raw_value="x",
        strategy="regex",
        error="(not expected in practice — extractors don't set both)",
    )
    assert _classify(res) == "ok"


def _envelope(raw: dict) -> dict:
    return {
        "portal_id": "test",
        "external_id": "x",
        "canonical_url": "https://e.example",
        "content_hash": "sha256:test",
        "raw": raw,
    }


def test_fall_through_on_miss() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title": [
                FieldStrategy(strategy="jsonpath", path="raw.headline"),  # missing -> miss
                FieldStrategy(strategy="jsonpath", path="raw.title"),  # present -> ok
            ],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"title": "Senior Engineer"}),
        config=cfg,
    )
    assert nv.title == "Senior Engineer"
    attempts = nv.extraction_metadata["title"]["attempts"]
    assert [a["outcome"] for a in attempts] == ["miss", "ok"]
    assert nv.extraction_metadata["title"]["strategy"] == "jsonpath"


def test_fall_through_on_blank_string() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title": [
                FieldStrategy(strategy="jsonpath", path="raw.headline"),  # "" -> blank
                FieldStrategy(strategy="jsonpath", path="raw.title"),  # ok
            ],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"headline": "   ", "title": "Backend Eng"}),
        config=cfg,
    )
    assert nv.title == "Backend Eng"
    outcomes = [a["outcome"] for a in nv.extraction_metadata["title"]["attempts"]]
    assert outcomes == ["blank", "ok"]


def test_fall_through_on_extractor_error() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title": [
                FieldStrategy(
                    strategy="regex", path="raw.headline", pattern=r"^(.+)$"
                ),  # path resolves to dict -> error
                FieldStrategy(strategy="jsonpath", path="raw.title"),  # ok
            ],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"headline": {"nested": "x"}, "title": "Lead Eng"}),
        config=cfg,
    )
    assert nv.title == "Lead Eng"
    outcomes = [a["outcome"] for a in nv.extraction_metadata["title"]["attempts"]]
    assert outcomes == ["error", "ok"]


def test_attempts_recorded_even_when_first_strategy_wins() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"title": "T"}),
        config=cfg,
    )
    attempts = nv.extraction_metadata["title"]["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["outcome"] == "ok"
    assert attempts[0]["strategy"] == "jsonpath"


def test_all_strategies_fail_records_error() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title": [
                FieldStrategy(strategy="jsonpath", path="raw.headline"),
                FieldStrategy(strategy="jsonpath", path="raw.subject"),
            ],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({}),
        config=cfg,
    )
    assert nv.title == "(missing title)"
    assert any(err.field == "title" for err in nv.extraction_errors)
    attempts = nv.extraction_metadata["title"]["attempts"]
    assert [a["outcome"] for a in attempts] == ["miss", "miss"]


def test_single_blank_strategy_is_treated_as_missing() -> None:
    """A lone blank-returning strategy must NOT be recorded as valid.

    Regression for the bug where _try_strategies returned a found=True
    blank ExtractionResult after the fall-through loop, causing the
    field to be marked valid in extraction_metadata and added to
    `extracted` despite being empty.
    """
    cfg = FieldMappingConfig(
        fields={
            "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"title": "   "}),
        config=cfg,
    )
    assert nv.title == "(missing title)"
    err = next(e for e in nv.extraction_errors if e.field == "title")
    assert err.reason == "no strategy produced a non-blank value"
    assert nv.extraction_metadata["title"]["validation_status"] == "missing"
    attempts = nv.extraction_metadata["title"]["attempts"]
    assert [a["outcome"] for a in attempts] == ["blank"]


def test_final_blank_after_miss_is_treated_as_missing() -> None:
    """When the last strategy returns blank after earlier misses, the field is missing."""
    cfg = FieldMappingConfig(
        fields={
            "title": [
                FieldStrategy(strategy="jsonpath", path="raw.headline"),
                FieldStrategy(strategy="jsonpath", path="raw.title"),
            ],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"title": ""}),
        config=cfg,
    )
    assert nv.title == "(missing title)"
    err = next(e for e in nv.extraction_errors if e.field == "title")
    assert err.reason == "no strategy produced a non-blank value"
    assert nv.extraction_metadata["title"]["validation_status"] == "missing"
    outcomes = [a["outcome"] for a in nv.extraction_metadata["title"]["attempts"]]
    assert outcomes == ["miss", "blank"]


def test_blank_result_does_not_leak_into_extracted_for_downstream_reads() -> None:
    """A blank-only field must not populate ctx.extracted so recursive reads see a miss."""
    cfg = FieldMappingConfig(
        fields={
            "description_plain": [
                FieldStrategy(strategy="jsonpath", path="raw.body"),  # blank
            ],
            "summary": [
                FieldStrategy(strategy="jsonpath", path="extracted.description_plain"),
            ],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"body": "   "}),
        config=cfg,
    )
    err_fields = {err.field for err in nv.extraction_errors}
    assert "description_plain" in err_fields
    assert "summary" in err_fields
