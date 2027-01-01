"""Cheap, non-LLM extraction of the fields the ATS detection stage needs.

Runs the existing extractor strategies for ``company_name`` / ``apply_url`` /
``description_html``, skipping any ``llm`` strategy so detection never pays for
a model call before deciding whether to skip normalization entirely. Pure and
SQLAlchemy-free, matching the package boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import FieldMappingConfig
from .extractors import ExtractorContext, ExtractorStrategy
from .extractors.css_selector import CssSelectorExtractor
from .extractors.html_to_text import HtmlToTextExtractor
from .extractors.jsonpath import JsonPathExtractor
from .extractors.literal import LiteralExtractor
from .extractors.regex import RegexExtractor

_DETECTION_FIELDS = ("company_name", "apply_url", "description_html")

_NON_LLM: dict[str, ExtractorStrategy] = {
    "jsonpath": JsonPathExtractor(),
    "regex": RegexExtractor(),
    "css_selector": CssSelectorExtractor(),
    "literal": LiteralExtractor(),
    "html_to_text": HtmlToTextExtractor(),
}


@dataclass(frozen=True)
class DetectionFields:
    company_name: str | None
    apply_url: str | None
    description_html: str | None


def extract_detection_fields(
    *, envelope: dict[str, Any], config: FieldMappingConfig
) -> DetectionFields:
    raw = envelope.get("raw") or {}
    ctx = ExtractorContext(raw=raw, envelope=envelope, extracted={})
    values: dict[str, str | None] = {
        field: _first_non_llm(field, config, ctx) for field in _DETECTION_FIELDS
    }
    return DetectionFields(
        company_name=values["company_name"],
        apply_url=values["apply_url"],
        description_html=values["description_html"],
    )


def _first_non_llm(
    field: str, config: FieldMappingConfig, ctx: ExtractorContext
) -> str | None:
    for spec in config.fields.get(field, []):
        extractor = _NON_LLM.get(spec.strategy)
        if extractor is None:
            continue
        res = extractor.extract(spec, ctx)
        if res.found and isinstance(res.raw_value, (str, int, float)) and res.raw_value != "":
            return str(res.raw_value)
    return None
