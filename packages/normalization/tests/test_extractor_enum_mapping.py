from __future__ import annotations

from typing import Any

from jobfitengine_normalization.config import EnumFieldMapping, FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.enum_fuzzy import (
    EnumFuzzyDefaults,
    EnumFuzzyMatcher,
)
from jobfitengine_normalization.extractors.enum_mapping import EnumMappingExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def _build_extractor(
    mappings: dict[str, str],
    *,
    fuzzy: dict[str, Any] | None = None,
    defaults: EnumFuzzyDefaults | None = None,
) -> EnumMappingExtractor:
    blob: dict = {"mappings": mappings}
    if fuzzy is not None:
        blob["fuzzy"] = fuzzy
    field = EnumFieldMapping.model_validate(blob)
    matcher = EnumFuzzyMatcher(field, defaults or EnumFuzzyDefaults())
    return EnumMappingExtractor(matcher)


_REMOTE_MAPPINGS = {
    "TELECOMMUTE": "remote",
    "REMOTE":      "remote",
    "hybrid work": "hybrid",
    "home office": "hybrid",
    "onsite":      "onsite",
}


def test_exact_match() -> None:
    ext = _build_extractor(_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.job_location_type"),
        _ctx({"job_location_type": "TELECOMMUTE"}),
    )
    assert res.found and res.raw_value == "remote"
    assert res.source_path == "enum_mapping[exact]:raw.job_location_type"


def test_case_insensitive_match() -> None:
    ext = _build_extractor(_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "telecommute"}),
    )
    assert res.found and res.raw_value == "remote"


def test_fuzzy_match_when_enabled_at_field_level() -> None:
    ext = _build_extractor(
        _REMOTE_MAPPINGS, fuzzy={"max_l_dist": 1, "min_length": 5},
    )
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "hybrid-work"}),
    )
    assert res.found and res.raw_value == "hybrid"
    assert res.source_path == "enum_mapping[fuzzy:dist=1]:raw.kind"


def test_no_match_returns_not_found_with_enum_mapping_prefix() -> None:
    ext = _build_extractor(
        _REMOTE_MAPPINGS, fuzzy={"max_l_dist": 0, "min_length": 5},
    )
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "potato"}),
    )
    assert not res.found and res.raw_value is None
    assert res.source_path == "enum_mapping:raw.kind"


def test_missing_path_argument_is_error() -> None:
    ext = _build_extractor(_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path=None),
        _ctx({"job_location_type": "TELECOMMUTE"}),
    )
    assert not res.found
    assert res.error == "enum_mapping strategy requires 'path'"


def test_non_string_input_is_error() -> None:
    ext = _build_extractor(_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": 42}),
    )
    assert not res.found
    assert res.error is not None
    assert "expects str" in res.error
