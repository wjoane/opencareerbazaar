"""Regression: enum canonicalization works via chained strategies.

A ``regex`` strategy extracts a raw string into an intermediate field; a
subsequent ``enum_mapping`` strategy reads from ``extracted.<field_raw>``
and canonicalizes the value, including fuzzy matching.
"""

from __future__ import annotations

from opencareerbazaar_normalization import NormalizationPipeline
from opencareerbazaar_normalization.config import FieldMappingConfig
from opencareerbazaar_normalization.extractors.enum_fuzzy import EnumFuzzyDefaults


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
    return FieldMappingConfig.model_validate(
        {
            "fields": {
                "title": [{"strategy": "jsonpath", "path": "raw.title"}],
                "company_name": [{"strategy": "jsonpath", "path": "raw.company"}],
                "employment_type_raw": [
                    {
                        "strategy": "regex",
                        "path": "raw.commitment_blob",
                        "pattern": r"Type:\s+(\S+)",
                    },
                ],
                "employment_type": [
                    {
                        "strategy": "enum_mapping",
                        "path": "extracted.employment_type_raw",
                        "mapping": {"Full-time": "full_time"},
                    },
                ],
            },
        }
    )


def test_chained_fuzzy_canonicalization() -> None:
    pipeline = NormalizationPipeline(
        normalizer_version="test",
        enum_fuzzy_defaults=EnumFuzzyDefaults(max_l_dist=1, min_length=5),
    )
    result = pipeline.run(envelope=_envelope("Full-tyme"), config=_config())
    meta = result.extraction_metadata["employment_type"]
    assert meta["strategy"] == "enum_mapping"
    assert "fuzzy" in (meta["source_path"] or "")
    assert meta["raw_value"] == "full_time"


def test_chained_exact_canonicalization() -> None:
    pipeline = NormalizationPipeline(normalizer_version="test")
    result = pipeline.run(envelope=_envelope("Full-time"), config=_config())
    meta = result.extraction_metadata["employment_type"]
    assert meta["strategy"] == "enum_mapping"
    assert "exact" in (meta["source_path"] or "")
    assert meta["raw_value"] == "full_time"
