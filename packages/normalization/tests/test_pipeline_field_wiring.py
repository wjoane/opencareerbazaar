from decimal import Decimal

from opencareerbazaar_normalization.config import FieldMappingConfig
from opencareerbazaar_normalization.enums import ValidationStatus
from opencareerbazaar_normalization.pipeline import NormalizationPipeline
from opencareerbazaar_shared.enums import Seniority, WfaPolicy


def _envelope(raw: dict) -> dict:
    return {
        "portal_id": "p",
        "external_id": "e",
        "canonical_url": "http://x/1",
        "content_hash": "sha256:abc",
        "raw": raw,
    }


def _run(raw: dict, fields: dict) -> object:
    cfg = FieldMappingConfig.model_validate({"fields": fields})
    return NormalizationPipeline(normalizer_version="t").run(envelope=_envelope(raw), config=cfg)


def test_enum_and_numeric_fields_flow_to_contract():
    nv = _run(
        {"title": "Eng", "wfa": "unlimited", "sen": "senior", "days": "30"},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "work_from_anywhere": [{"strategy": "jsonpath", "path": "raw.wfa"}],
            "seniority": [{"strategy": "jsonpath", "path": "raw.sen"}],
            "wfa_days_per_year": [{"strategy": "jsonpath", "path": "raw.days"}],
        },
    )
    assert nv.work_from_anywhere is WfaPolicy.UNLIMITED
    assert nv.seniority is Seniority.SENIOR
    assert nv.wfa_days_per_year == 30


def test_bad_enum_value_becomes_none():
    nv = _run(
        {"title": "Eng", "wfa": "definitely"},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "work_from_anywhere": [{"strategy": "jsonpath", "path": "raw.wfa"}],
        },
    )
    assert nv.work_from_anywhere is None


def test_out_of_range_numeric_becomes_none_not_crash():
    nv = _run(
        {"title": "Eng", "exp": "999"},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "experience_min_years": [{"strategy": "jsonpath", "path": "raw.exp"}],
        },
    )
    assert nv.experience_min_years is None


def test_decimal_in_range_flows():
    nv = _run(
        {"title": "Eng", "exp": "5"},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "experience_min_years": [{"strategy": "jsonpath", "path": "raw.exp"}],
        },
    )
    assert nv.experience_min_years == Decimal("5")


def test_coercion_failure_is_flagged_invalid():
    cfg = FieldMappingConfig.model_validate(
        {
            "fields": {
                "title": [{"strategy": "jsonpath", "path": "raw.title"}],
                "work_from_anywhere": [{"strategy": "jsonpath", "path": "raw.wfa"}],
            }
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"title": "Eng", "wfa": "definitely"}), config=cfg
    )
    meta = nv.extraction_metadata["work_from_anywhere"]
    assert meta["validation_status"] == ValidationStatus.INVALID.value
    assert any(e.field == "work_from_anywhere" for e in nv.extraction_errors)


def test_skills_are_derived_from_raw_skills_text():
    nv = _run(
        {"title": "Eng", "tags": "Python, Docker, and Terraform"},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "skills_raw": [{"strategy": "jsonpath", "path": "raw.tags"}],
        },
    )
    assert nv.skills == ["Python", "Docker", "Terraform"]


def test_explicit_skills_win_over_raw_skills_text():
    nv = _run(
        {"title": "Eng", "tags": "Sales", "skills": ["Python"]},
        {
            "title": [{"strategy": "jsonpath", "path": "raw.title"}],
            "skills_raw": [{"strategy": "jsonpath", "path": "raw.tags"}],
            "skills": [{"strategy": "jsonpath", "path": "raw.skills"}],
        },
    )
    assert nv.skills == ["Python"]
