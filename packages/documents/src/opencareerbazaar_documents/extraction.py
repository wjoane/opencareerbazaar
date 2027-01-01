"""ProfileExtractionPipeline: one completion call turning resume text into ProfileData.

Failure policy mirrors ``EnhancementPipeline``: a *permanent* problem (4xx
gateway error, blank/non-JSON response, schema-invalid payload, uncomposable
prompt) is swallowed into a failed :class:`ProfileExtractionResult`; a
*transient* gateway failure (timeout / 5xx / 429) is re-raised so the Celery
caller can autoretry.

Security: resume text is sensitive personal data AND untrusted LLM input.
Neither the prompt nor the raw response is ever logged (stricter than
enhancement — no DEBUG escape hatch). Prompt injection is an accepted bounded
risk: output must validate against ``ProfileData`` or the extraction fails.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

from pydantic import ValidationError

from opencareerbazaar_ai.prompts import PromptError, get_prompt
from opencareerbazaar_llm_gateway import CompletionClient, LLMGatewayError, is_transient
from opencareerbazaar_shared.json_parse import parse_json_object
from opencareerbazaar_shared.logging import get_logger

from .contracts import ProfileData

PROMPT_KEY = "documents/profile_extraction"

log = get_logger("documents", "general")


@dataclass(frozen=True, slots=True)
class ProfileExtractionResult:
    profile: ProfileData | None = None
    error: str | None = None
    model: str | None = None
    prompt_version: int | None = None
    latency_ms: int | None = None


class ProfileExtractionPipeline:
    def __init__(
        self,
        *,
        completion_client: CompletionClient,
        completion_model: str,
        timeout_seconds: float | None = None,
    ) -> None:
        self._client = completion_client
        self._model = completion_model
        self._timeout = timeout_seconds

    def run(self, resume_text: str) -> ProfileExtractionResult:
        if not resume_text.strip():
            return ProfileExtractionResult(error="resume text is empty")
        try:
            template = get_prompt(PROMPT_KEY)
            prompt = template.render({"resume_text": resume_text})
        except PromptError as err:
            log.warn("profile extraction prompt failed", error_type=type(err).__name__)
            return ProfileExtractionResult(error="prompt could not be composed")

        model = template.model or self._model
        started = perf_counter()
        try:
            text = self._client.complete_text(
                model=model, prompt=prompt, timeout_seconds=self._timeout
            )
        except LLMGatewayError as err:
            log.warn(
                "profile extraction llm failed",
                model=model,
                error_type=type(err).__name__,
                transient=is_transient(err),
            )
            if is_transient(err):
                raise
            return ProfileExtractionResult(
                error=str(err), model=model, prompt_version=template.version
            )
        latency_ms = round((perf_counter() - started) * 1000)

        parsed = parse_json_object(text or "")
        if parsed is None:
            log.warn(
                "profile extraction response not a json object",
                model=model,
                latency_ms=latency_ms,
            )
            return ProfileExtractionResult(
                error="response was not a JSON object",
                model=model,
                prompt_version=template.version,
                latency_ms=latency_ms,
            )
        try:
            profile = ProfileData.model_validate(parsed)
        except ValidationError:
            log.warn(
                "profile extraction response failed schema validation",
                model=model,
                latency_ms=latency_ms,
            )
            return ProfileExtractionResult(
                error="response did not match the profile schema",
                model=model,
                prompt_version=template.version,
                latency_ms=latency_ms,
            )
        log.info("profile extracted", model=model, latency_ms=latency_ms)
        return ProfileExtractionResult(
            profile=profile,
            model=model,
            prompt_version=template.version,
            latency_ms=latency_ms,
        )


__all__ = ["PROMPT_KEY", "ProfileExtractionPipeline", "ProfileExtractionResult"]
