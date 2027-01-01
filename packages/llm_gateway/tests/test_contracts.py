import pytest
from pydantic import ValidationError

from opencareerbazaar_llm_gateway.contracts import CompletionRequest, CompletionResponse
from opencareerbazaar_llm_gateway.errors import CompletionError, LLMGatewayError


def test_completion_request_requires_nonempty_model_and_prompt():
    req = CompletionRequest(model="m", prompt="hello")
    assert req.model == "m"
    assert req.prompt == "hello"
    with pytest.raises(ValidationError):
        CompletionRequest(model="", prompt="hello")
    with pytest.raises(ValidationError):
        CompletionRequest(model="m", prompt="")


def test_completion_request_is_frozen():
    req = CompletionRequest(model="m", prompt="p")
    with pytest.raises(ValidationError):
        req.model = "other"


def test_completion_response_carries_text():
    resp = CompletionResponse(model="m", text="answer", finish_reason="stop")
    assert resp.text == "answer"


def test_error_hierarchy_and_provider_fields():
    err = CompletionError("boom", provider_status=503, provider_detail="busy")
    assert isinstance(err, LLMGatewayError)
    assert err.provider_status == 503
    assert err.provider_detail == "busy"
