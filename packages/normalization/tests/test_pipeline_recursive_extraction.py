from __future__ import annotations

from opencareerbazaar_normalization import NormalizationPipeline
from opencareerbazaar_normalization.config import FieldMappingConfig, FieldStrategy


def _envelope(raw: dict) -> dict:
    return {
        "portal_id": "test",
        "external_id": "rec-1",
        "canonical_url": "https://e.example/rec-1",
        "content_hash": "sha256:test",
        "raw": raw,
    }


def test_regex_reads_extracted_field_populated_earlier_in_loop() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title": [FieldStrategy(strategy="jsonpath", path="raw.title")],
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.description")],
            "description_plain": [
                FieldStrategy(strategy="html_to_text", path="extracted.description_html"),
            ],
            "salary_min_raw": [
                FieldStrategy(
                    strategy="regex",
                    path="extracted.description_plain",
                    pattern=r"Salary[:\s]+\$?([0-9,]+)",
                ),
            ],
        }
    )
    envelope = _envelope(
        {
            "title": "Backend Engineer",
            "description": "<p>We pay competitively. Salary: $90000 per year.</p>",
        }
    )
    nv = NormalizationPipeline(normalizer_version="t").run(envelope=envelope, config=cfg)

    assert nv.title == "Backend Engineer"
    salary_meta = nv.extraction_metadata["salary_min_raw"]
    assert salary_meta["raw_value"] == "90000"
    assert "extracted.description_plain" in (salary_meta["source_path"] or "")


def test_chain_records_extracted_source_in_attempts() -> None:
    cfg = FieldMappingConfig(
        fields={
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.description")],
            "description_plain": [
                FieldStrategy(strategy="html_to_text", path="extracted.description_html"),
            ],
        }
    )
    envelope = _envelope({"description": "<p>hello world</p>"})
    nv = NormalizationPipeline(normalizer_version="t").run(envelope=envelope, config=cfg)

    attempts = nv.extraction_metadata["description_plain"]["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["outcome"] == "ok"
    assert attempts[0]["strategy"] == "html_to_text"
    assert "extracted.description_html" in (attempts[0]["source_path"] or "")
