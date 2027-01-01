from __future__ import annotations

from opencareerbazaar_normalization import NormalizationPipeline
from opencareerbazaar_normalization.config import FieldMappingConfig, FieldStrategy


def _envelope(raw: dict) -> dict:
    return {
        "portal_id": "test",
        "external_id": "fr-1",
        "canonical_url": "https://e.example/fr-1",
        "content_hash": "sha256:test",
        "raw": raw,
    }


def test_forward_reference_to_undeclared_field_falls_through() -> None:
    cfg = FieldMappingConfig(
        fields={
            "salary_min_raw": [
                FieldStrategy(
                    strategy="regex",
                    path="extracted.description_plain",  # never declared
                    pattern=r"\$([0-9]+)",
                ),
                FieldStrategy(strategy="regex", path="raw.body", pattern=r"\$([0-9]+)"),
            ],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"body": "we pay $50000"}),
        config=cfg,
    )
    outcomes = [a["outcome"] for a in nv.extraction_metadata["salary_min_raw"]["attempts"]]
    # First attempt resolves to None -> regex errors with "did not resolve to a string".
    assert outcomes[0] in {"miss", "error"}
    assert outcomes[-1] == "ok"
    assert nv.extraction_metadata["salary_min_raw"]["raw_value"] == "50000"


def test_forward_reference_to_failed_upstream_field_falls_through() -> None:
    cfg = FieldMappingConfig(
        fields={
            "description_html": [
                FieldStrategy(strategy="jsonpath", path="raw.description"),  # missing -> miss
            ],
            "description_plain": [
                FieldStrategy(
                    strategy="html_to_text", path="extracted.description_html"
                ),  # upstream failed
                FieldStrategy(strategy="jsonpath", path="raw.body"),  # fallback
            ],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({"body": "fallback text"}),
        config=cfg,
    )
    outcomes = [a["outcome"] for a in nv.extraction_metadata["description_plain"]["attempts"]]
    assert outcomes[-1] == "ok"
    assert nv.extraction_metadata["description_plain"]["raw_value"] == "fallback text"


def test_all_strategies_failing_via_forward_ref_emits_extraction_error() -> None:
    cfg = FieldMappingConfig(
        fields={
            "salary_min_raw": [
                FieldStrategy(
                    strategy="regex", path="extracted.never_declared", pattern=r"\$([0-9]+)"
                ),
            ],
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(
        envelope=_envelope({}),
        config=cfg,
    )
    assert any(err.field == "salary_min_raw" for err in nv.extraction_errors)
