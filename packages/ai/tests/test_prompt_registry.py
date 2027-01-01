import pytest

from opencareerbazaar_ai.prompts.model import PromptError
from opencareerbazaar_ai.prompts.registry import get_prompt


def test_loads_work_from_anywhere_prompt():
    tmpl = get_prompt("normalization/work_from_anywhere")
    assert tmpl.key == "normalization/work_from_anywhere"
    assert tmpl.version >= 1
    assert tmpl.input_vars == ("extracted.description_plain",)
    assert "cannot_determine" in (tmpl.allowed_outputs or ())


def test_render_with_description():
    tmpl = get_prompt("normalization/work_from_anywhere")
    rendered = tmpl.render({"extracted.description_plain": "Fully remote, work anywhere."})
    assert "Fully remote, work anywhere." in rendered


def test_unknown_key_raises():
    with pytest.raises(PromptError):
        get_prompt("normalization/does_not_exist")


def test_cache_returns_same_object():
    assert get_prompt("normalization/work_from_anywhere") is get_prompt(
        "normalization/work_from_anywhere"
    )


def test_loads_matching_score_fit_prompt():
    tmpl = get_prompt("matching/score_fit")
    assert tmpl.key == "matching/score_fit"
    assert tmpl.version == 2
    assert tmpl.input_vars == ("profile_json", "job_json", "dimensions_spec")


def test_matching_score_fit_renders_all_input_vars():
    tmpl = get_prompt("matching/score_fit")
    rendered = tmpl.render(
        {
            "profile_json": "PROFILE-DATA",
            "job_json": "JOB-DATA",
            "dimensions_spec": "SPEC-DATA",
        }
    )
    assert "PROFILE-DATA" in rendered
    assert "JOB-DATA" in rendered
    assert "SPEC-DATA" in rendered
