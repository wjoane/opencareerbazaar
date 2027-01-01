"""Value-set and sentinel tests for the normalization pipeline enums."""

from __future__ import annotations

import pytest

from opencareerbazaar_normalization import enums

PIPELINE_ENUMS = [
    enums.NormalizationStatus,
    enums.ExtractionStrategy,
    enums.ValidationStatus,
]


@pytest.mark.parametrize(
    ("enum_cls", "expected_values"),
    [
        (enums.NormalizationStatus, {"pending", "completed", "failed"}),
        (
            enums.ExtractionStrategy,
            {
                "jsonpath",
                "jmespath",
                "html_to_markdown",
                "html_to_text",
                "regex",
                "css_selector",
                "xpath",
                "enum_mapping",
                "heuristic",
                "llm",
                "literal",
            },
        ),
        (enums.ValidationStatus, {"valid", "invalid", "missing", "skipped"}),
    ],
)
def test_enum_values(enum_cls: type, expected_values: set[str]) -> None:
    assert {member.value for member in enum_cls} == expected_values


@pytest.mark.parametrize("enum_cls", PIPELINE_ENUMS)
def test_no_unspecified_sentinel(enum_cls: type) -> None:
    forbidden = {"unspecified", "unknown"}
    assert not {m.value for m in enum_cls} & forbidden, (
        f"{enum_cls.__name__} must not contain a sentinel value; use NULL instead"
    )


def test_html_to_text_strategy_present() -> None:
    from opencareerbazaar_normalization.enums import ExtractionStrategy

    assert ExtractionStrategy.HTML_TO_TEXT.value == "html_to_text"
