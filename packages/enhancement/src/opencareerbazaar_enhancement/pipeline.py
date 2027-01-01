"""EnhancementPipeline: one completion call to gap-fill canonical fields.

Reuses the deterministic machinery: the JSON response is wrapped as an extractor
envelope, read per field with the existing ``jsonpath`` extractor, then coerced
via ``ENHANCEMENT_FIELD_COERCERS``. The full prompt and raw response are logged
only at ``DEBUG`` level for troubleshooting; at the default ``INFO`` level neither
the prompt content nor the response is emitted.

Failure policy:

* a *permanent* LLM problem (4xx gateway error, blank/non-JSON response,
  uncomposable prompt) is swallowed — an :class:`EnhancementResult` with errors
  is returned and the cluster keeps its gaps NULL;
* a *transient* gateway failure (timeout / 5xx / 429) is re-raised so the caller
  (Celery task) can autoretry instead of permanently losing the enhancement.

Security: the prompt embeds untrusted scraped content (``title`` /
``description_plain``), so prompt injection is possible. It is an accepted,
out-of-scope risk here — the blast radius is bounded because every model value is
run through ``ENHANCEMENT_FIELD_COERCERS`` and a non-coercible value is dropped to
NULL rather than written. See the M15 design spec's Security section.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field as dc_field
from datetime import datetime, timezone
from time import perf_counter
from typing import Any

from opencareerbazaar_ai.prompts import ComposedPrompt, EnhancementPromptBuilder, PromptError
from opencareerbazaar_llm_gateway import CompletionClient, LLMGatewayError, is_transient
from opencareerbazaar_normalization import (
    ENHANCEMENT_FIELD_COERCERS,
    ExtractionError,
    ExtractorContext,
    FieldStrategy,
    JsonPathExtractor,
    is_blank,
    shorten,
)
from opencareerbazaar_shared.json_parse import parse_json_object
from opencareerbazaar_shared.logging import get_logger

from .config import EnhancementConfig

log = get_logger("enhancement", "general")

_ENHANCEMENT_STRATEGY = "llm_enhancement"

_RANGES = (
    ("salary_min", "salary_max"),
    ("experience_min_years", "experience_max_years"),
)
"""Field pairs the database requires to be ordered."""

RANGE_FIELDS = tuple(field for pair in _RANGES for field in pair)
"""Fields the caller must always pass, even when the config does not fill them."""


@dataclass(frozen=True, slots=True)
class EnhancementResult:
    updated: dict[str, Any] = dc_field(default_factory=dict)
    meta: dict[str, dict[str, Any]] = dc_field(default_factory=dict)
    errors: list[ExtractionError] = dc_field(default_factory=list)


def _error(reason: str, field: str = "_enhancement") -> ExtractionError:
    return ExtractionError(field=field, reason=reason, strategies_attempted=[_ENHANCEMENT_STRATEGY])


def _inverted_range_fields(
    cluster_fields: Mapping[str, Any], updated: Mapping[str, Any]
) -> list[str]:
    """Return the updated fields that would leave a range with its minimum on top."""
    values = {**cluster_fields, **updated}
    return [
        field
        for low, high in _RANGES
        if values.get(low) is not None
        and values.get(high) is not None
        and values[low] > values[high]
        for field in (low, high)
        if field in updated
    ]


class EnhancementPipeline:
    """Stateless. Construct once with an injected completion client; run many."""

    def __init__(
        self,
        *,
        completion_client: CompletionClient | None,
        completion_model: str | None,
    ) -> None:
        self._client = completion_client
        self._model = completion_model
        self._extractor = JsonPathExtractor()
        self._builder = EnhancementPromptBuilder()

    def run(
        self,
        *,
        cluster_fields: Mapping[str, Any],
        content: Mapping[str, str],
        config: EnhancementConfig,
    ) -> EnhancementResult:
        gaps = [f for f in config.fields if is_blank(cluster_fields.get(f))]
        if not gaps:
            return EnhancementResult()
        if self._client is None or self._model is None:
            return EnhancementResult(errors=[_error("llm gateway not configured")])

        try:
            composed = self._builder.build(config.prompt_key, gaps, content)
        except PromptError as err:
            log.warn(
                "enhancement prompt build failed",
                prompt_key=config.prompt_key,
                error_type=type(err).__name__,
            )
            return EnhancementResult(errors=[_error("prompt could not be composed")])
        model = composed.model or self._model

        log.debug(
            "enhancement prompt",
            prompt_key=config.prompt_key,
            model=model,
            prompt_chars=len(composed.prompt),
        )

        started = perf_counter()
        try:
            text = self._client.complete_text(
                model=model,
                prompt=composed.prompt,
                timeout_seconds=config.timeout_seconds,
            )
        except LLMGatewayError as err:
            log.warn(
                "enhancement llm failed",
                prompt_key=config.prompt_key,
                model=model,
                error_type=type(err).__name__,
                transient=is_transient(err),
            )
            if is_transient(err):
                raise
            return EnhancementResult(errors=[_error(str(err))])
        elapsed_ms = round((perf_counter() - started) * 1000)

        log.debug(
            "enhancement response",
            prompt_key=config.prompt_key,
            model=model,
            latency_ms=elapsed_ms,
            response=text,
        )

        parsed = parse_json_object(text or "")
        if parsed is None:
            log.warn(
                "enhancement response not a json object",
                prompt_key=config.prompt_key,
                model=model,
                latency_ms=elapsed_ms,
            )
            return EnhancementResult(errors=[_error("response was not a JSON object")])

        return self._fill(cluster_fields, gaps, parsed, config, model, elapsed_ms, composed)

    def _fill(
        self,
        cluster_fields: Mapping[str, Any],
        gaps: list[str],
        parsed: dict[str, Any],
        config: EnhancementConfig,
        model: str,
        elapsed_ms: int,
        composed: ComposedPrompt,
    ) -> EnhancementResult:
        ctx = ExtractorContext(raw=parsed, envelope={"raw": parsed})
        source = f"llm:{config.prompt_key}@v{composed.version}"
        updated: dict[str, Any] = {}
        meta: dict[str, dict[str, Any]] = {}
        errors: list[ExtractionError] = []

        for fld in gaps:
            res = self._extractor.extract(
                FieldStrategy(strategy="jsonpath", path=f"raw.{fld}"), ctx
            )
            if not res.found:
                continue
            refusal = composed.refusal_outputs.get(fld)
            if refusal is not None and res.raw_value == refusal:
                continue  # explicit refusal token == "unknown" -> clean NULL, not an error
            value = ENHANCEMENT_FIELD_COERCERS[fld](res.raw_value)
            if value is None:
                if not is_blank(res.raw_value):
                    errors.append(_error("enhancement value could not be coerced", fld))
                continue
            updated[fld] = value
            meta[fld] = {
                "strategy": _ENHANCEMENT_STRATEGY,
                "source_path": source,
                "raw_value": shorten(res.raw_value),
                "processed_at": datetime.now(tz=timezone.utc).isoformat(),
            }

        for fld in _inverted_range_fields(cluster_fields, updated):
            del updated[fld], meta[fld]
            errors.append(_error("enhancement range has its minimum above its maximum", fld))

        log.info(
            "enhancement complete",
            prompt_key=config.prompt_key,
            model=model,
            latency_ms=elapsed_ms,
            gaps=len(gaps),
            filled=len(updated),
        )
        return EnhancementResult(updated=updated, meta=meta, errors=errors)


__all__ = ["RANGE_FIELDS", "EnhancementPipeline", "EnhancementResult"]
