def test_public_api_exports():
    import jobfitengine_llm_gateway as g

    assert {
        "CompletionClient",
        "CompletionRequest",
        "CompletionResponse",
        "CompletionError",
        "LLMGatewayError",
        "DeterministicFakeCompletionClient",
        "LiteLLMCompletionClient",
    } <= set(g.__all__)
    # importable from the top level
    g.DeterministicFakeCompletionClient(default_response="x")
