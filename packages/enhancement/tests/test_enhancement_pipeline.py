from __future__ import annotations

import json
from decimal import Decimal

import pytest

from opencareerbazaar_enhancement import (
    EnhancementConfig,
    EnhancementPipeline,
    EnhancementResult,
)
from opencareerbazaar_shared.enums import RemotePolicy, SalaryPeriod, Seniority
from opencareerbazaar_llm_gateway import CompletionError, DeterministicFakeCompletionClient

CONTENT = {"title": "Senior Engineer", "description_plain": "Lead the backend team."}


def _config(fields):
    return EnhancementConfig.model_validate({"prompt_key": "enhancement/default", "fields": fields})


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
        cluster_fields={"seniority": None, "remote_policy": None},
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
        cluster_fields={"seniority": Seniority.MID},  # already filled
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
        cluster_fields={"seniority": None},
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
        cluster_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors == []


def test_explicit_null_value_leaves_field_null_without_error():
    client = DeterministicFakeCompletionClient(default_response=json.dumps({"seniority": None}))
    result = _pipeline(client).run(
        cluster_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors == []


def test_language_name_is_resolved_to_iso_code():
    # Regression: the model returns the language *name* for the free-text
    # language_of_listing field. It must be resolved to the ISO 639-1 alpha-2
    # code so the VARCHAR(2) column is never overflowed (was
    # StringDataRightTruncation on commit).
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"language_of_listing": "English"})
    )
    result = _pipeline(client).run(
        cluster_fields={"language_of_listing": None},
        content=CONTENT,
        config=_config(["language_of_listing"]),
    )
    assert result.updated == {"language_of_listing": "en"}
    assert result.errors == []


def test_prompt_build_failure_is_swallowed(monkeypatch):
    from opencareerbazaar_ai.prompts import PromptError

    client = DeterministicFakeCompletionClient(default_response="{}")
    pipe = _pipeline(client)
    monkeypatch.setattr(
        pipe._builder,
        "build",
        lambda *a, **k: (_ for _ in ()).throw(PromptError("bad scaffold")),
    )
    result = pipe.run(
        cluster_fields={"seniority": None},
        content=CONTENT,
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
            cluster_fields={"seniority": None},
            content=CONTENT,
            config=_config(["seniority"]),
        )


def test_permanent_gateway_error_is_swallowed():
    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("bad request", provider_status=400)

    result = _pipeline(_Boom()).run(
        cluster_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors and result.errors[0].field == "_enhancement"


def test_missing_json_key_leaves_field_null_without_error():
    client = DeterministicFakeCompletionClient(default_response=json.dumps({"seniority": "senior"}))
    result = _pipeline(client).run(
        cluster_fields={"seniority": None, "remote_policy": None},
        content=CONTENT,
        config=_config(["seniority", "remote_policy"]),
    )
    assert result.updated == {"seniority": Seniority.SENIOR}
    assert "remote_policy" not in result.updated
    assert result.errors == []


def test_non_json_response_returns_empty_with_error():
    client = DeterministicFakeCompletionClient(default_response="sorry, I cannot help")
    result = _pipeline(client).run(
        cluster_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )
    assert result.updated == {}
    assert result.errors and result.errors[0].field == "_enhancement"


def test_logs_prompt_length_and_response_at_debug_level(monkeypatch):
    # Debug mode surfaces the raw LLM response but only the length of the prompt,
    # which would otherwise put up to 20,000 characters on one line. The facade logs through loguru, not stdlib logging, so
    # capture the module logger directly — caplog would see nothing.
    import opencareerbazaar_enhancement.pipeline as pipeline_module

    recorder = _RecordingLogger()
    monkeypatch.setattr(pipeline_module, "log", recorder)

    response = json.dumps({"seniority": "senior"})
    client = DeterministicFakeCompletionClient(default_response=response)
    _pipeline(client).run(
        cluster_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )

    debug = [context for level, _m, context in recorder.records if level == "debug"]
    lengths = [c["prompt_chars"] for c in debug if "prompt_chars" in c]
    responses = [c["response"] for c in debug if "response" in c]
    assert lengths == [client.calls[0][1]]
    assert "Lead the backend team." not in str(debug)  # job description
    assert responses == [response]  # the raw llm response, verbatim


def test_non_debug_logs_never_contain_prompt_or_response(monkeypatch):
    # Security: only debug carries the prompt/response. Production runs at INFO,
    # so the prompt content and extracted values must never appear above debug.
    import opencareerbazaar_enhancement.pipeline as pipeline_module

    recorder = _RecordingLogger()
    monkeypatch.setattr(pipeline_module, "log", recorder)

    client = DeterministicFakeCompletionClient(default_response=json.dumps({"seniority": "senior"}))
    _pipeline(client).run(
        cluster_fields={"seniority": None},
        content=CONTENT,
        config=_config(["seniority"]),
    )

    blob = " ".join(
        message + " " + " ".join(f"{k}={v}" for k, v in context.items())
        for level, message, context in recorder.records
        if level != "debug"
    )
    assert "Lead the backend team." not in blob  # description text
    assert "Senior Engineer" not in blob  # title text
    assert "senior" not in blob  # the extracted value


def test_fills_missing_skills_from_a_json_array():
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"skills": ["Python", "PostgreSQL"]})
    )
    result = _pipeline(client).run(
        cluster_fields={"skills": None}, content=CONTENT, config=_config(["skills"])
    )
    assert result.updated == {"skills": ["Python", "PostgreSQL"]}
    assert result.errors == []


def _fill(response: dict, cluster_fields: dict) -> EnhancementResult:
    client = DeterministicFakeCompletionClient(default_response=json.dumps(response))
    return _pipeline(client).run(
        cluster_fields=cluster_fields, content=CONTENT, config=_config(list(cluster_fields))
    )


def test_fills_a_stated_salary():
    result = _fill(
        {
            "salary_min": 90000,
            "salary_max": "120000",
            "salary_currency": "usd",
            "salary_period": "yearly",
        },
        dict.fromkeys(["salary_min", "salary_max", "salary_currency", "salary_period"]),
    )
    assert result.updated == {
        "salary_min": Decimal("90000"),
        "salary_max": Decimal("120000"),
        "salary_currency": "USD",
        "salary_period": SalaryPeriod.YEARLY,
    }


def test_inverted_range_is_dropped_so_other_fields_are_still_saved():
    """The database rejects min > max, which would lose every filled field."""
    result = _fill(
        {"salary_min": 120, "salary_max": 90, "seniority": "senior"},
        dict.fromkeys(["salary_min", "salary_max", "seniority"]),
    )
    assert result.updated == {"seniority": Seniority.SENIOR}
    assert {e.field for e in result.errors} == {"salary_min", "salary_max"}


def test_value_inverting_a_range_with_a_stored_bound_is_dropped():
    result = _fill(
        {"experience_max_years": 3},
        {"experience_min_years": Decimal(5), "experience_max_years": None},
    )
    assert result.updated == {}
