import logging

from opencareerbazaar_ai.prompts.model import PromptTemplate
from opencareerbazaar_llm_gateway import DeterministicFakeCompletionClient
from opencareerbazaar_llm_gateway.errors import CompletionError

import opencareerbazaar_normalization.extractors.llm as _llm_mod
from opencareerbazaar_normalization.config import FieldStrategy
from opencareerbazaar_normalization.extractors.base import ExtractorContext
from opencareerbazaar_normalization.extractors.llm import LLMExtractor


def _ctx(description: str | None) -> ExtractorContext:
    extracted = {} if description is None else {"description_plain": description}
    return ExtractorContext(raw={}, envelope={"raw": {}}, extracted=extracted)


def _spec() -> FieldStrategy:
    return FieldStrategy(strategy="llm", prompt_key="normalization/work_from_anywhere")


def test_happy_path_returns_model_text():
    client = DeterministicFakeCompletionClient(
        default_response="cannot_determine",
        responses={"Fully remote": "unlimited"},
    )
    ext = LLMExtractor(client, "test-model")
    res = ext.extract(_spec(), _ctx("Fully remote role."))
    assert res.found is True
    assert res.raw_value == "unlimited"
    assert res.source_path.startswith("llm:normalization/work_from_anywhere@v")


def test_no_client_falls_through():
    res = LLMExtractor(None, None).extract(_spec(), _ctx("x"))
    assert res.found is False


def test_missing_prompt_key_falls_through():
    client = DeterministicFakeCompletionClient(default_response="x")
    res = LLMExtractor(client, "m").extract(FieldStrategy(strategy="llm"), _ctx("x"))
    assert res.found is False
    assert "prompt_key" in (res.error or "")


def test_blank_input_var_falls_through():
    client = DeterministicFakeCompletionClient(default_response="x")
    res = LLMExtractor(client, "m").extract(_spec(), _ctx(None))
    assert res.found is False


def test_gateway_error_falls_through(monkeypatch):
    class Boom:
        def complete_text(self, **_):
            raise CompletionError("upstream down")

    res = LLMExtractor(Boom(), "m").extract(_spec(), _ctx("desc"))
    assert res.found is False
    assert "upstream down" in (res.error or "")


def test_blank_response_falls_through():
    client = DeterministicFakeCompletionClient(default_response="   ")
    res = LLMExtractor(client, "m").extract(_spec(), _ctx("desc"))
    assert res.found is False


def test_prompt_text_is_never_logged(caplog):
    client = DeterministicFakeCompletionClient(default_response="Yes unrestricted")
    with caplog.at_level(logging.DEBUG):
        LLMExtractor(client, "m").extract(_spec(), _ctx("SENSITIVE DESCRIPTION TEXT"))
    assert "SENSITIVE DESCRIPTION TEXT" not in caplog.text
    assert "Yes unrestricted" not in caplog.text


def _fake_tmpl(*, model: str | None = None) -> PromptTemplate:
    return PromptTemplate(
        key="normalization/work_from_anywhere",
        version=2,
        description="d",
        input_vars=("extracted.description_plain",),
        template="classify: {extracted.description_plain}",
        model=model,
    )


def test_prompt_model_override_takes_precedence(monkeypatch):
    monkeypatch.setattr(_llm_mod, "get_prompt", lambda _key: _fake_tmpl(model="prompt-model"))
    client = DeterministicFakeCompletionClient(default_response="unlimited")
    LLMExtractor(client, "pipeline-model").extract(_spec(), _ctx("some text"))
    assert client.calls[0][0] == "prompt-model"


def test_pipeline_default_used_when_prompt_has_no_model(monkeypatch):
    monkeypatch.setattr(_llm_mod, "get_prompt", lambda _key: _fake_tmpl(model=None))
    client = DeterministicFakeCompletionClient(default_response="unlimited")
    LLMExtractor(client, "pipeline-model").extract(_spec(), _ctx("some text"))
    assert client.calls[0][0] == "pipeline-model"


def test_no_effective_model_falls_through(monkeypatch):
    monkeypatch.setattr(_llm_mod, "get_prompt", lambda _key: _fake_tmpl(model=None))
    client = DeterministicFakeCompletionClient(default_response="unlimited")
    res = LLMExtractor(client, None).extract(_spec(), _ctx("some text"))
    assert res.found is False
    assert "model" in (res.error or "").lower()
