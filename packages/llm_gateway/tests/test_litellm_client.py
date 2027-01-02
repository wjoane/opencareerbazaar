import httpx
import pytest

from opencareerbazaar_llm_gateway.clients.litellm import LiteLLMCompletionClient
from opencareerbazaar_llm_gateway.errors import CompletionError


def _client(handler) -> LiteLLMCompletionClient:
    return LiteLLMCompletionClient(
        base_url="http://litellm:4000", transport=httpx.MockTransport(handler)
    )


def test_happy_path_returns_text():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/chat/completions"
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "Yes unrestricted"}, "finish_reason": "stop"}]
            },
        )

    with _client(handler) as client:
        assert client.complete_text(model="ollama/llama3.1", prompt="p") == "Yes unrestricted"


def test_non_200_raises_with_provider_status():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="overloaded")

    with _client(handler) as client:
        with pytest.raises(CompletionError) as exc:
            client.complete_text(model="m", prompt="p")
    assert exc.value.provider_status == 503


def test_non_json_body_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="not json")

    with _client(handler) as client:
        with pytest.raises(CompletionError):
            client.complete_text(model="m", prompt="p")


def test_missing_choices_raises():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": []})

    with _client(handler) as client:
        with pytest.raises(CompletionError):
            client.complete_text(model="m", prompt="p")


def test_network_error_wrapped():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with _client(handler) as client:
        with pytest.raises(CompletionError):
            client.complete_text(model="m", prompt="p")
