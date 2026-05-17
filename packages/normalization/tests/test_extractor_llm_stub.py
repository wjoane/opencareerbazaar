from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.llm import LLMExtractor


def test_llm_stub_raises_not_implemented() -> None:
    ext = LLMExtractor()
    res = ext.extract(
        FieldStrategy(strategy="llm", prompt="extract_salary"),
        ExtractorContext(raw={}, envelope={}),
    )
    assert not res.found
    assert res.error and "llm" in res.error.lower()
