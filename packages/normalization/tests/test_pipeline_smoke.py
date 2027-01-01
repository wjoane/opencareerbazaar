"""End-to-end: tiny inline envelope -> NormalizedJobVersion."""

from __future__ import annotations

from datetime import timezone

from opencareerbazaar_normalization import (
    FieldMappingConfig,
    NormalizationPipeline,
)
from opencareerbazaar_normalization.config import FieldStrategy
from opencareerbazaar_shared.enums import EmploymentType
from opencareerbazaar_normalization.extractors.enum_fuzzy import EnumFuzzyDefaults


def test_lever_minimal() -> None:
    cfg = FieldMappingConfig.model_validate(
        {
            "fields": {
                "title": [{"strategy": "jsonpath", "path": "raw.title"}],
                "company_name": [{"strategy": "jsonpath", "path": "raw.company"}],
                "description_html": [{"strategy": "jsonpath", "path": "raw.description_html"}],
                "apply_url": [{"strategy": "jsonpath", "path": "raw.apply_url"}],
                "posted_at": [{"strategy": "jsonpath", "path": "raw.posted_at"}],
                "primary_location": [{"strategy": "jsonpath", "path": "raw.location"}],
                "employment_type": [
                    {
                        "strategy": "enum_mapping",
                        "path": "raw.commitment",
                        "mapping": {"Full-time": "full_time"},
                    }
                ],
            },
        }
    )
    envelope = {
        "schema_version": 1,
        "portal_id": "lever-palantir",
        "external_id": "abc",
        "canonical_url": "https://jobs.lever.co/palantir/abc",
        "content_hash": "sha256:deadbeef",
        "fetched_at": "2026-05-16T13:08:12Z",
        "raw": {
            "title": "Senior Engineer",
            "company": "Palantir",
            "description_html": "<p>Hello.</p>",
            "apply_url": "https://jobs.lever.co/palantir/abc/apply",
            "posted_at": 1776177179312,
            "location": "Seattle, WA",
            "commitment": "Full-time",
        },
    }

    pipeline = NormalizationPipeline(normalizer_version="0.1.0")
    nv = pipeline.run(envelope=envelope, config=cfg)

    assert nv.title == "Senior Engineer"
    assert nv.company.name == "Palantir"
    assert nv.employment_type == EmploymentType.FULL_TIME
    assert nv.locations and nv.locations[0].country_iso2 == "US"
    assert nv.locations[0].city == "Seattle"
    assert nv.posted_at and nv.posted_at.tzinfo is timezone.utc
    assert "title" in nv.extraction_metadata
    assert nv.extraction_metadata["title"]["strategy"] == "jsonpath"
    assert nv.fingerprint_hash.startswith("sha256:")


def _employment_type_envelope(raw_commitment: str) -> dict:
    return {
        "portal_id": "lever-palantir",
        "external_id": "abc",
        "canonical_url": "https://jobs.lever.co/palantir/abc",
        "content_hash": "sha256:deadbeef",
        "raw": {
            "title": "Senior Engineer",
            "company": "Palantir",
            "description_html": "<p>Hello.</p>",
            "commitment": raw_commitment,
        },
    }


def test_inline_mapping_drives_normalization_end_to_end() -> None:
    """An inline ``mapping:`` resolves enum fields end-to-end. The flat table is an
    exact-match shorthand that still inherits the global fuzzy defaults, so a
    near-miss (edit distance 1) resolves too."""
    base_fields = {
        "title": [{"strategy": "jsonpath", "path": "raw.title"}],
        "company_name": [{"strategy": "jsonpath", "path": "raw.company"}],
        "description_html": [{"strategy": "jsonpath", "path": "raw.description_html"}],
    }
    cfg = FieldMappingConfig.model_validate(
        {
            "fields": {
                **base_fields,
                "employment_type": [
                    {
                        "strategy": "enum_mapping",
                        "path": "raw.commitment",
                        "mapping": {"Full-time": "full_time", "Part-time": "part_time"},
                    },
                ],
            },
        }
    )
    pipeline = NormalizationPipeline(normalizer_version="0.1.0")

    exact = pipeline.run(envelope=_employment_type_envelope("Full-time"), config=cfg)
    assert exact.employment_type == EmploymentType.FULL_TIME

    fuzzy = pipeline.run(envelope=_employment_type_envelope("Part-tim"), config=cfg)
    assert fuzzy.employment_type == EmploymentType.PART_TIME


def test_global_max_dist_zero_disables_fuzzy() -> None:
    """The global enum edit-distance budget governs fuzziness pipeline-wide.
    Setting it to 0 makes enum matching exact-only, so a near-miss no longer
    resolves — there is no per-field/per-portal knob anymore."""
    cfg = FieldMappingConfig.model_validate(
        {
            "fields": {
                "title": [{"strategy": "jsonpath", "path": "raw.title"}],
                "company_name": [{"strategy": "jsonpath", "path": "raw.company"}],
                "description_html": [{"strategy": "jsonpath", "path": "raw.description_html"}],
                "employment_type": [
                    {
                        "strategy": "enum_mapping",
                        "path": "raw.commitment",
                        "mapping": {"Full-time": "full_time", "Part-time": "part_time"},
                    },
                ],
            },
        }
    )
    pipeline = NormalizationPipeline(
        normalizer_version="0.1.0",
        enum_fuzzy_defaults=EnumFuzzyDefaults(max_l_dist=0),
    )

    assert (
        pipeline.run(
            envelope=_employment_type_envelope("Full-time"),
            config=cfg,
        ).employment_type
        == EmploymentType.FULL_TIME
    )
    # With the global distance budget at 0, the near-miss no longer resolves.
    assert (
        pipeline.run(
            envelope=_employment_type_envelope("Part-tim"),
            config=cfg,
        ).employment_type
        is None
    )


def test_invalid_url_flagged_invalid_and_emits_extraction_error() -> None:
    """A successfully-extracted but malformed apply_url must:
    1) end up as None on the canonical record (no garbage in column),
    2) flip its meta entry to validation_status=invalid,
    3) record the post-normalization value in metadata, and
    4) emit an ExtractionError so partial=True surfaces the data issue.
    """
    cfg = FieldMappingConfig(
        fields={
            "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
            "company_name": [FieldStrategy(strategy="jsonpath", path="raw.company")],
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.body_html")],
            "apply_url": [FieldStrategy(strategy="jsonpath", path="raw.apply_url")],
        },
    )
    envelope = {
        "portal_id": "p",
        "external_id": "x",
        "canonical_url": "https://x",
        "content_hash": "h",
        "raw": {
            "title": "T",
            "company": "C",
            "body_html": "<p>x</p>",
            "apply_url": "javascript:alert(1)",
        },
    }
    pipeline = NormalizationPipeline(normalizer_version="0.1.0")
    nv = pipeline.run(envelope=envelope, config=cfg)

    assert nv.apply_url is None
    apply_meta = nv.extraction_metadata["apply_url"]
    assert apply_meta["validation_status"] == "invalid"
    assert apply_meta["normalized_value"] is None
    assert apply_meta["raw_value"] == "javascript:alert(1)"
    assert any(e.field == "apply_url" for e in nv.extraction_errors)
    assert nv.partial is True


def test_valid_url_flagged_valid_and_records_normalized_value() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
            "company_name": [FieldStrategy(strategy="jsonpath", path="raw.company")],
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.body_html")],
            "apply_url": [FieldStrategy(strategy="jsonpath", path="raw.apply_url")],
        },
    )
    envelope = {
        "portal_id": "p",
        "external_id": "x",
        "canonical_url": "https://x",
        "content_hash": "h",
        "raw": {
            "title": "T",
            "company": "C",
            "body_html": "<p>x</p>",
            "apply_url": "https://Example.COM/Apply?utm_source=x&id=1",
        },
    }
    nv = NormalizationPipeline(normalizer_version="0.1.0").run(envelope=envelope, config=cfg)

    assert nv.apply_url == "https://example.com/Apply?id=1"
    meta = nv.extraction_metadata["apply_url"]
    assert meta["validation_status"] == "valid"
    assert meta["normalized_value"] == "https://example.com/Apply?id=1"


def test_derived_salary_currency_is_validated() -> None:
    """salary_currency is produced by the Ashby salary normalizer from the
    structured compensation block, not by a direct extraction. The
    validation pass must still catch non-ISO 4217 codes via a synthetic
    meta entry whose provenance points back to the upstream
    salary_ashby field."""
    cfg = FieldMappingConfig(
        fields={
            "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
            "company_name": [FieldStrategy(strategy="jsonpath", path="raw.company")],
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.body_html")],
            "salary_ashby": [FieldStrategy(strategy="jsonpath", path="raw.compensation")],
        },
    )
    envelope = {
        "portal_id": "ashby-demo",
        "external_id": "x",
        "canonical_url": "https://x",
        "content_hash": "h",
        "raw": {
            "title": "T",
            "company": "C",
            "body_html": "<p>x</p>",
            # Ashby compensation block; currencyCode is 3 letters (so
            # Pydantic accepts it) but it isn't a real ISO 4217 code.
            "compensation": {
                "summaryComponents": [
                    {
                        "compensationType": "Salary",
                        "interval": "1 year",
                        "minValue": 100000,
                        "maxValue": 150000,
                        "currencyCode": "ZZZ",
                    },
                ],
            },
        },
    }
    nv = NormalizationPipeline(normalizer_version="0.1.0").run(envelope=envelope, config=cfg)

    assert nv.salary_currency == "ZZZ"
    currency_meta = nv.extraction_metadata["salary_currency"]
    assert currency_meta["validation_status"] == "invalid"
    assert currency_meta["normalized_value"] == "ZZZ"
    assert currency_meta["source_path"] == "salary_ashby"
    assert any(
        e.field == "salary_currency" and "ISO 4217" in e.reason for e in nv.extraction_errors
    )


def test_pipeline_emits_fingerprint_loose() -> None:
    """Every NormalizedJobVersion carries both strict and loose fingerprints."""

    cfg = FieldMappingConfig(
        fields={
            "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
            "company_name": [FieldStrategy(strategy="jsonpath", path="raw.company")],
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.description_html")],
            "primary_location": [FieldStrategy(strategy="jsonpath", path="raw.location")],
        },
    )
    envelope = {
        "portal_id": "lever-palantir",
        "external_id": "abc",
        "canonical_url": "https://jobs.lever.co/palantir/abc",
        "content_hash": "sha256:deadbeef",
        "raw": {
            "title": "Senior Engineer",
            "company": "Palantir",
            "description_html": "<p>Hello.</p>",
            "location": "Seattle, WA",
        },
    }

    pipeline = NormalizationPipeline(normalizer_version="test")
    nv = pipeline.run(envelope=envelope, config=cfg)

    assert nv.fingerprint_hash.startswith("sha256:")
    assert nv.fingerprint_loose.startswith("sha256:")
    assert nv.fingerprint_loose != nv.fingerprint_hash


def test_missing_optional_field_records_error_and_continues() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
            "company_name": [FieldStrategy(strategy="jsonpath", path="raw.company")],
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.body_html")],
            "salary_min_raw": [
                FieldStrategy(strategy="regex", path="raw.body_text", pattern=r"\$\d+\.\d+/h")
            ],
        },
    )
    envelope = {
        "portal_id": "p",
        "external_id": "x",
        "canonical_url": "https://x",
        "content_hash": "h",
        "raw": {
            "title": "T",
            "company": "C",
            "body_html": "<p>desc</p>",
            "body_text": "no salary mentioned",
        },
    }
    pipeline = NormalizationPipeline(normalizer_version="0.1.0")
    nv = pipeline.run(envelope=envelope, config=cfg)
    assert nv.partial is True
    assert any(e.field == "salary_min_raw" for e in nv.extraction_errors)
    assert nv.title == "T"
