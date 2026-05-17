"""LLM extractor stub.

LLM fallback is explicitly deferred from the MVP. The class exists so
that ``llm`` strategies in portal configs validate, but calling
``extract`` returns ``found=False`` with a clear error so the pipeline
can fall through to the next strategy.

When the LLM gateway lands, replace this with a real implementation
behind ``packages/ai/llm_gateway``.
"""

from __future__ import annotations

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class LLMExtractor:
    name = "llm"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:  # noqa: ARG002
        return ExtractionResult(
            found=False, strategy=self.name,
            error="LLM extractor is not implemented in the MVP; fall through to next strategy",
        )
