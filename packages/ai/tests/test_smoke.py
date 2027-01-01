def test_public_prompts_api():
    from opencareerbazaar_ai.prompts import PromptError, PromptTemplate, get_prompt

    assert PromptError is not None
    assert PromptTemplate is not None
    assert get_prompt("normalization/work_from_anywhere").version >= 1
