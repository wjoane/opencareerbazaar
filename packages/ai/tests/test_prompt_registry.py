import pytest

from jobfitengine_ai.prompts.model import PromptError
from jobfitengine_ai.prompts.registry import get_prompt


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
