"""Regression: post-extraction enum canonicalization is fuzzy (spec M2.2 §6.2).

A non-enum_mapping strategy (here: regex) extracts a string that maps to
an enum-canonical value. The pipeline's _apply_enum_mapping post-step
must run that string through the same EnumFuzzyMatcher the enum_mapping
extractor would have used.
"""

from __future__ import annotations

from jobfitengine_normalization import NormalizationPipeline
from jobfitengine_normalization.config import FieldMappingConfig
from jobfitengine_normalization.extractors.enum_fuzzy import EnumFuzzyDefaults


def _envelope(commitment: str) -> dict:
    return {
        "portal_id": "test-portal",
        "external_id": "test-external",
        "canonical_url": "https://example.com/jobs/123",
        "content_hash": "sha256:test",
        "raw": {
            "title": "Test Job",
            "company": "Test Co",
            "commitment_blob": f"Type: {commitment}",
        },
    }


def _config() -> FieldMappingConfig:
    return FieldMappingConfig.model_validate({
        "fields": {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "company_name": [{"strategy": "jsonpath", "path": "raw.company"}],
            "employment_type": [
                {"strategy": "regex", "path": "raw.commitment_blob",
                 "pattern": r"Type:\s+(\S+)"},
            ],
        },
        "enum_mappings": {
            "employment_type": {
                "fuzzy": {"max_l_dist": 1, "min_length": 5},
                "mappings": {"Full-time": "full_time"},
            },
        },
    })


def test_post_extraction_fuzzy_canonicalization() -> None:
    pipeline = NormalizationPipeline(
        normalizer_version="test",
        enum_fuzzy_defaults=EnumFuzzyDefaults(max_l_dist=1, min_length=5),
    )
    result = pipeline.run(envelope=_envelope("Full-tyme"), config=_config())
    meta = result.extraction_metadata["employment_type"]
    assert meta["strategy"].endswith("+enum_mapping[fuzzy:dist=1]")
    assert meta["raw_value"] == "full_time" or meta["normalized_value"] == "full_time"


def test_post_extraction_exact_canonicalization() -> None:
    pipeline = NormalizationPipeline(normalizer_version="test")
    result = pipeline.run(envelope=_envelope("Full-time"), config=_config())
    meta = result.extraction_metadata["employment_type"]
    assert meta["strategy"].endswith("+enum_mapping[exact]")
