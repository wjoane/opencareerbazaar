import pytest
from pydantic import ValidationError

from opencareerbazaar_normalization.config import FieldStrategy


def test_prompt_key_is_accepted():
    s = FieldStrategy(strategy="llm", prompt_key="normalization/work_from_anywhere")
    assert s.prompt_key == "normalization/work_from_anywhere"


def test_inline_prompt_is_rejected():
    with pytest.raises(ValidationError):
        FieldStrategy(strategy="llm", prompt="inline text no longer allowed")
