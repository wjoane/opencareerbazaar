"""LLM extractor: render a versioned prompt and call the completion gateway.

Returns ``found=False`` (fall through to the next strategy, never raises) when
the gateway is not configured, the prompt is missing/unknown, a declared input
variable is blank, the gateway errors, or the response is blank. Never logs the
prompt or the response text (they may contain sensitive content).
"""

from __future__ import annotations

from time import perf_counter
from typing import Any

from opencareerbazaar_ai.prompts import PromptError, get_prompt
from opencareerbazaar_llm_gateway import CompletionClient, LLMGatewayError
from opencareerbazaar_shared.logging import get_logger

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext, _resolve_path

log = get_logger("normalization")


def _is_blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


class LLMExtractor:
    name = "llm"

    def __init__(
        self, completion_client: CompletionClient | None = None, model: str | None = None
    ) -> None:
        self._client = completion_client
        self._model = model

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if self._client is None:
            return ExtractionResult(
                found=False, strategy=self.name, error="llm gateway not configured"
            )
        client = self._client

        prepared = self._build_prompt(spec, ctx)
        if isinstance(prepared, ExtractionResult):
            return prepared
        prompt, version, model_override = prepared
        model = model_override or self._model
        if model is None:
            return ExtractionResult(found=False, strategy=self.name, error="no model configured")

        started = perf_counter()
        try:
            text = client.complete_text(
                model=model, prompt=prompt, timeout_seconds=spec.timeout_seconds
            )
        except LLMGatewayError as err:
            log.warn(
                "llm extraction failed",
                prompt_key=spec.prompt_key,
                model=model,
                error_type=type(err).__name__,
            )
            return ExtractionResult(found=False, strategy=self.name, error=str(err))
        elapsed_ms = round((perf_counter() - started) * 1000)

        text = (text or "").strip()
        if not text:
            log.debug(
                "llm extraction empty",
                prompt_key=spec.prompt_key,
                model=model,
                latency_ms=elapsed_ms,
            )
            return ExtractionResult(
                found=False, strategy=self.name, source_path=f"llm:{spec.prompt_key}"
            )
        log.debug(
            "llm extraction ok",
            prompt_key=spec.prompt_key,
            model=model,
            latency_ms=elapsed_ms,
        )
        return ExtractionResult(
            found=True,
            raw_value=text,
            strategy=self.name,
            source_path=f"llm:{spec.prompt_key}@v{version}",
        )

    def _build_prompt(
        self, spec: FieldStrategy, ctx: ExtractorContext
    ) -> tuple[str, int, str | None] | ExtractionResult:
        """Render the versioned prompt, or return a fall-through result.

        Returns ``(rendered_prompt, prompt_version, model_override)`` on success,
        where ``model_override`` is ``None`` when the prompt has no model preference.
        Returns ``ExtractionResult(found=False)`` when the strategy lacks a
        ``prompt_key``, the prompt is unknown, or a declared input variable
        resolves blank.
        """
        if not spec.prompt_key:
            return ExtractionResult(
                found=False, strategy=self.name, error="llm strategy requires 'prompt_key'"
            )
        try:
            tmpl = get_prompt(spec.prompt_key)
        except PromptError as err:
            return ExtractionResult(found=False, strategy=self.name, error=str(err))

        values: dict[str, str] = {}
        for var in tmpl.input_vars:
            resolved = _resolve_path(var, ctx)
            if _is_blank(resolved):
                return ExtractionResult(
                    found=False,
                    strategy=self.name,
                    source_path=var,
                    error=f"llm input {var!r} is blank",
                )
            values[var] = str(resolved)
        return tmpl.render(values), tmpl.version, tmpl.model
