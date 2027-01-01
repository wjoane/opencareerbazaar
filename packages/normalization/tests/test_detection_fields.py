from opencareerbazaar_normalization.config import FieldMappingConfig, FieldStrategy
from opencareerbazaar_normalization.detection_fields import (
    DetectionFields,
    extract_detection_fields,
)


def _config(fields):
    return FieldMappingConfig(fields=fields)


def test_extracts_company_apply_and_description():
    config = _config(
        {
            "company_name": [FieldStrategy(strategy="jsonpath", path="raw.company")],
            "apply_url": [FieldStrategy(strategy="jsonpath", path="raw.link")],
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.body")],
        }
    )
    envelope = {
        "raw": {
            "company": "Deel",
            "link": "https://jobs.ashbyhq.com/Deel/x",
            "body": "<a href='x'>apply</a>",
        }
    }
    out = extract_detection_fields(envelope=envelope, config=config)
    assert out == DetectionFields(
        company_name="Deel",
        apply_url="https://jobs.ashbyhq.com/Deel/x",
        description_html="<a href='x'>apply</a>",
    )


def test_skips_llm_strategy_for_company_name():
    config = _config(
        {
            "company_name": [FieldStrategy(strategy="llm", prompt_key="x")],
        }
    )
    out = extract_detection_fields(envelope={"raw": {}}, config=config)
    assert out.company_name is None


def test_missing_fields_yield_none():
    out = extract_detection_fields(envelope={"raw": {}}, config=_config({}))
    assert out == DetectionFields(None, None, None)


def test_non_scalar_extracted_value_is_skipped():
    config = _config(
        {
            "company_name": [FieldStrategy(strategy="jsonpath", path="raw.company")],
        }
    )
    envelope = {"raw": {"company": {"nested": "Deel"}}}
    out = extract_detection_fields(envelope=envelope, config=config)
    assert out.company_name is None  # a dict is not a usable scalar detection value
