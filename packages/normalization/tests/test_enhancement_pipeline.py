from __future__ import annotations

import json

import pytest

from jobfitengine_normalization import (
    EnhancementConfig,
    EnhancementPipeline,
    EnhancementResult,
)
from jobfitengine_shared.enums import RemotePolicy, Seniority
from jobfitengine_llm_gateway import CompletionError, DeterministicFakeCompletionClient

CONTENT = {"title": "Senior Engineer", "description_plain": "Lead the backend team."}


def _config(fields):
    return EnhancementConfig.model_validate(
        {"prompt_key": "enhancement/default", "fields": fields}
    )


def _pipeline(client):
    return EnhancementPipeline(
        completion_client=client,
        completion_model="ollama/qwen3:4b",
    )


class _RecordingLogger:
    """Captures every facade log call (message + context) without a real sink."""

    def __init__(self) -> None:
        self.records: list[tuple[str, str, dict]] = []

    def __getattr__(self, level: str):
        def _emit(message: str, **context) -> None:
            self.records.append((level, message, context))

        return _emit


def test_fills_only_missing_fields():
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"seniority": "senior", "remote_policy": "remote"})
    )
    result = _pipeline(client).run(
        version_fields={"seniority": None, "remote_policy": None},
        content=CONTENT,
        config=_config(["seniority", "remote_policy"]),
    )
    assert isinstance(result, EnhancementResult)
    assert result.updated == {
        "seniority": Seniority.SENIOR,
        "remote_policy": RemotePolicy.REMOTE,
    }
    assert result.errors == []
    assert result.meta["seniority"]["strategy"] == "llm_enhancement"
    assert len(client.calls) == 1  # one call for both fields


def test_already_set_field_is_not_a_gap_and_no_call_made():
    client = DeterministicFakeCompletionClient(default_response="{}")
    result = _pipeline(client).run(
        version_fields={"seniority": Seniority.MID},  # already filled
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert client.calls == []  # no gaps -> no LLM call


def test_uncoercible_value_records_error_and_stays_null():
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"seniority": "wizard"})  # not a Seniority
    )
    result = _pipeline(client).run(
        version_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors and result.errors[0].field == "seniority"


def test_refusal_token_is_clean_null_without_error():
    # The model returning a field's refusal token == "unknown"; that is a clean
    # NULL, not a coercion error.
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"seniority": "cannot_determine"})
    )
    result = _pipeline(client).run(
        version_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors == []


def test_explicit_null_value_leaves_field_null_without_error():
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"seniority": None})
    )
    result = _pipeline(client).run(
        version_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors == []


def test_prompt_build_failure_is_swallowed(monkeypatch):
    from jobfitengine_ai.prompts import PromptError

    client = DeterministicFakeCompletionClient(default_response="{}")
    pipe = _pipeline(client)
    monkeypatch.setattr(
        pipe._builder, "build",
        lambda *a, **k: (_ for _ in ()).throw(PromptError("bad scaffold")),
    )
    result = pipe.run(
        version_fields={"seniority": None}, content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors and result.errors[0].field == "_enhancement"
    assert client.calls == []  # build failed before any LLM call


def test_transient_gateway_error_propagates_for_retry():
    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("upstream down", provider_status=503)

    with pytest.raises(CompletionError):
        _pipeline(_Boom()).run(
            version_fields={"seniority": None}, content=CONTENT,
            config=_config(["seniority"]),
        )


def test_permanent_gateway_error_is_swallowed():
    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("bad request", provider_status=400)

    result = _pipeline(_Boom()).run(
        version_fields={"seniority": None}, content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors and result.errors[0].field == "_enhancement"


def test_missing_json_key_leaves_field_null_without_error():
    client = DeterministicFakeCompletionClient(default_response=json.dumps({"seniority": "senior"}))
    result = _pipeline(client).run(
        version_fields={"seniority": None, "remote_policy": None},
        content=CONTENT,
        config=_config(["seniority", "remote_policy"]),
    )
    assert result.updated == {"seniority": Seniority.SENIOR}
    assert "remote_policy" not in result.updated
    assert result.errors == []


def test_non_json_response_returns_empty_with_error():
    client = DeterministicFakeCompletionClient(default_response="sorry, I cannot help")
    result = _pipeline(client).run(
        version_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors and result.errors[0].field == "_enhancement"


def test_does_not_log_prompt_or_response(monkeypatch):
    # The facade logs through loguru, not stdlib logging, so capture the
    # module logger directly — caplog would see nothing and pass vacuously.
    import jobfitengine_normalization.enhancement.pipeline as pipeline_module

    recorder = _RecordingLogger()
    monkeypatch.setattr(pipeline_module, "log", recorder)

    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"seniority": "senior"})
    )
    _pipeline(client).run(
        version_fields={"seniority": None}, content=CONTENT,
        config=_config(["seniority"]),
    )

    assert recorder.records, "pipeline should have logged at least once"
    blob = " ".join(
        message + " " + " ".join(f"{k}={v}" for k, v in context.items())
        for _level, message, context in recorder.records
    )
    assert "Lead the backend team." not in blob  # description text
    assert "Senior Engineer" not in blob  # title text
    assert "senior" not in blob  # the extracted value
