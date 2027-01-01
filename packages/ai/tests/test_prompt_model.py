import pytest
from pydantic import ValidationError

from opencareerbazaar_ai.prompts.model import PromptError, PromptTemplate


def _valid() -> PromptTemplate:
    return PromptTemplate(
        key="t/x",
        version=1,
        description="d",
        input_vars=("extracted.description_plain",),
        template="Answer using {extracted.description_plain}",
    )


def test_render_substitutes_declared_vars():
    tmpl = _valid()
    assert tmpl.render({"extracted.description_plain": "REMOTE OK"}) == "Answer using REMOTE OK"


def test_undeclared_placeholder_rejected():
    with pytest.raises(ValidationError):
        PromptTemplate(
            key="t/x",
            version=1,
            description="d",
            input_vars=(),
            template="uses {extracted.foo}",
        )


def test_declared_but_unused_var_rejected():
    with pytest.raises(ValidationError):
        PromptTemplate(
            key="t/x",
            version=1,
            description="d",
            input_vars=("extracted.foo",),
            template="no placeholders here",
        )


def test_version_must_be_positive():
    with pytest.raises(ValidationError):
        PromptTemplate(
            key="t/x",
            version=0,
            description="d",
            input_vars=(),
            template="static",
        )


def test_render_missing_value_raises_prompt_error():
    tmpl = _valid()
    with pytest.raises(PromptError):
        tmpl.render({})


def test_model_defaults_to_none():
    tmpl = PromptTemplate(
        key="t/x",
        version=1,
        description="d",
        input_vars=("extracted.description_plain",),
        template="Answer using {extracted.description_plain}",
    )
    assert tmpl.model is None


def test_model_field_parses_when_set():
    tmpl = PromptTemplate(
        key="t/x",
        version=1,
        description="d",
        input_vars=("extracted.description_plain",),
        template="Answer using {extracted.description_plain}",
        model="ollama/qwen3:4b",
    )
    assert tmpl.model == "ollama/qwen3:4b"
