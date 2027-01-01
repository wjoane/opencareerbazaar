import pytest

from opencareerbazaar_llm_gateway.clients.base import CompletionClient
from opencareerbazaar_llm_gateway.clients.fake import DeterministicFakeCompletionClient
from opencareerbazaar_llm_gateway.contracts import CompletionRequest
from opencareerbazaar_llm_gateway.errors import CompletionError


def test_fake_satisfies_protocol():
    fake = DeterministicFakeCompletionClient(default_response="x")
    assert isinstance(fake, CompletionClient)


def test_substring_match_then_default():
    fake = DeterministicFakeCompletionClient(
        default_response="Can not tell",
        responses={"work from anywhere": "Yes unrestricted"},
    )
    assert (
        fake.complete_text(model="m", prompt="...allows work from anywhere?") == "Yes unrestricted"
    )
    assert fake.complete_text(model="m", prompt="unrelated") == "Can not tell"


def test_complete_returns_response_object():
    fake = DeterministicFakeCompletionClient(default_response="hi")
    out = fake.complete(CompletionRequest(model="m", prompt="p"))
    assert out.text == "hi"
    assert out.model == "m"


def test_empty_prompt_raises():
    fake = DeterministicFakeCompletionClient(default_response="x")
    with pytest.raises(CompletionError):
        fake.complete_text(model="m", prompt="")


def test_calls_recorded_without_prompt_text():
    fake = DeterministicFakeCompletionClient(default_response="x")
    fake.complete_text(model="m", prompt="secret description")
    assert fake.calls == [("m", len("secret description"))]
