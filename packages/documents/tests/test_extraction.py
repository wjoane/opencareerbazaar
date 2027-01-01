import json

import pytest

from opencareerbazaar_documents import ProfileExtractionPipeline
from opencareerbazaar_llm_gateway import (
    CompletionError,
    DeterministicFakeCompletionClient,
)

RESUME_TEXT = "Jane Doe\nSenior Engineer at Acme since 2020\nSkills: Python, SQL"

VALID_REPLY = json.dumps(
    {
        "contact": {"name": "Jane Doe"},
        "work_experience": [{"employer": "Acme", "title": "Senior Engineer", "start_date": "2020"}],
        "skills": ["Python", "SQL"],
    }
)


def _pipeline(client: DeterministicFakeCompletionClient) -> ProfileExtractionPipeline:
    return ProfileExtractionPipeline(completion_client=client, completion_model="test-model")


def test_happy_path_returns_validated_profile() -> None:
    client = DeterministicFakeCompletionClient(default_response=VALID_REPLY)
    result = _pipeline(client).run(RESUME_TEXT)
    assert result.profile is not None
    assert result.profile.contact is not None and result.profile.contact.name == "Jane Doe"
    assert result.profile.work_experience[0].employer == "Acme"
    assert result.error is None
    assert result.model == "test-model"
    assert result.prompt_version == 1
    assert client.calls, "the LLM should have been called once"


def test_reply_wrapped_in_fences_still_parses() -> None:
    client = DeterministicFakeCompletionClient(
        default_response=f"```json\n{VALID_REPLY}\n```"
    )
    result = _pipeline(client).run(RESUME_TEXT)
    assert result.profile is not None


def test_non_json_reply_is_permanent_failure() -> None:
    client = DeterministicFakeCompletionClient(default_response="I cannot help with that.")
    result = _pipeline(client).run(RESUME_TEXT)
    assert result.profile is None
    assert result.error == "response was not a JSON object"


def test_schema_invalid_reply_is_permanent_failure() -> None:
    client = DeterministicFakeCompletionClient(
        default_response=json.dumps({"work_experience": "not a list"})
    )
    result = _pipeline(client).run(RESUME_TEXT)
    assert result.profile is None
    assert result.error == "response did not match the profile schema"


def test_empty_resume_text_short_circuits_without_llm_call() -> None:
    client = DeterministicFakeCompletionClient(default_response=VALID_REPLY)
    result = _pipeline(client).run("   ")
    assert result.profile is None
    assert client.calls == []


class _TransientClient:
    def __enter__(self):  # pragma: no cover - protocol completeness
        return self

    def __exit__(self, *_: object) -> None:  # pragma: no cover
        return None

    def complete(self, request):  # pragma: no cover - not used
        raise NotImplementedError

    def complete_text(self, *, model, prompt, timeout_seconds=None):
        raise CompletionError("gateway timeout", provider_status=503)


class _PermanentClient(_TransientClient):
    def complete_text(self, *, model, prompt, timeout_seconds=None):
        raise CompletionError("bad request", provider_status=400)


def test_transient_gateway_error_reraises_for_retry() -> None:
    pipeline = ProfileExtractionPipeline(
        completion_client=_TransientClient(), completion_model="test-model"
    )
    with pytest.raises(CompletionError):
        pipeline.run(RESUME_TEXT)


def test_permanent_gateway_error_returns_failed_result() -> None:
    pipeline = ProfileExtractionPipeline(
        completion_client=_PermanentClient(), completion_model="test-model"
    )
    result = pipeline.run(RESUME_TEXT)
    assert result.profile is None
    assert result.error is not None
