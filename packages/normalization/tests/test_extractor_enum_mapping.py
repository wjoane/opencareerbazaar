from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.enum_mapping import EnumMappingExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


_REMOTE_MAPPINGS = {
    "TELECOMMUTE": "remote",
    "REMOTE": "remote",
    "hybrid work": "hybrid",
    "home office": "hybrid",
    "onsite": "onsite",
}


def test_exact_match() -> None:
    ext = EnumMappingExtractor(mappings=_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.job_location_type"),
        _ctx({"job_location_type": "TELECOMMUTE"}),
    )
    assert res.found and res.raw_value == "remote"


def test_case_insensitive_match() -> None:
    ext = EnumMappingExtractor(mappings=_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "telecommute"}),
    )
    assert res.found and res.raw_value == "remote"


def test_fuzzy_match_when_enabled() -> None:
    ext = EnumMappingExtractor(mappings=_REMOTE_MAPPINGS, fuzzy_threshold=85)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "hybrid-work"}),
    )
    assert res.found and res.raw_value == "hybrid"


def test_no_match_returns_not_found() -> None:
    ext = EnumMappingExtractor(mappings=_REMOTE_MAPPINGS, fuzzy_threshold=99)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "potato"}),
    )
    assert not res.found and res.raw_value is None
