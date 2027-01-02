from __future__ import annotations

import pytest

from opencareerbazaar_ai.prompts import ComposedPrompt, EnhancementPromptBuilder, PromptError


def test_build_composes_field_specs_and_content():
    composed = EnhancementPromptBuilder().build(
        "enhancement/default",
        ["seniority", "remote_policy"],
        {"title": "Senior Engineer", "description_plain": "Lead our backend team."},
    )
    assert isinstance(composed, ComposedPrompt)
    assert composed.expected_keys == ("seniority", "remote_policy")
    # The shared job content is injected exactly once.
    assert "Senior Engineer" in composed.prompt
    assert "Lead our backend team." in composed.prompt
    # Each field contributes an instruction line keyed by its name.
    assert "seniority:" in composed.prompt
    assert "remote_policy:" in composed.prompt
    # Allowed values are surfaced, refusal token excluded.
    assert "senior" in composed.prompt
    assert "cannot_determine" not in composed.prompt
    # Scaffold version + (absent) model override are surfaced.
    assert composed.version == 2
    assert composed.model is None
    # The per-field refusal token is surfaced so the consumer can treat a
    # returned refusal as a clean NULL rather than a coercion error.
    assert composed.refusal_outputs["remote_policy"] == "cannot_determine"
    assert composed.refusal_outputs["seniority"] == "cannot_determine"


def test_build_unknown_field_raises():
    with pytest.raises(PromptError):
        EnhancementPromptBuilder().build(
            "enhancement/default",
            ["not_a_real_field"],
            {"title": "x", "description_plain": "y"},
        )


def test_build_missing_content_var_raises():
    # Scaffold needs `title`; omitting it must fail loudly, not render "{title}".
    with pytest.raises(PromptError):
        EnhancementPromptBuilder().build(
            "enhancement/default",
            ["seniority"],
            {"description_plain": "y"},
        )


@pytest.mark.parametrize(
    "field",
    [
        "relocation_offered",
        "visa_sponsorship",
        "salary_equity",
        "salary_commission",
        "work_from_anywhere",
        "education_min",
    ],
)
def test_negative_answers_are_reserved_for_postings_that_say_so(field):
    """The model used to answer "no" for topics the posting never mentioned."""
    prompt = (
        EnhancementPromptBuilder()
        .build(
            "enhancement/default",
            [field],
            {"title": "x", "description_plain": "y"},
        )
        .prompt
    )
    line = next(row for row in prompt.splitlines() if row.strip().startswith(f"- {field}:"))
    assert "null when the text" in line
    assert "only when the text" in line
