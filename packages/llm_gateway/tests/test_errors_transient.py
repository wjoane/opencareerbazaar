from opencareerbazaar_llm_gateway import LLMGatewayError, is_transient


def test_no_status_is_transient() -> None:
    assert is_transient(LLMGatewayError("timeout"))


def test_5xx_429_408_are_transient() -> None:
    for status in (500, 503, 429, 408):
        assert is_transient(LLMGatewayError("x", provider_status=status))


def test_other_4xx_is_permanent() -> None:
    for status in (400, 401, 404, 422):
        assert not is_transient(LLMGatewayError("x", provider_status=status))
