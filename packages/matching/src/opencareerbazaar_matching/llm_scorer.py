"""LlmMatchScorer: the LLM judge behind the matching score.

Composes the ``matching/score_fit`` prompt from an injected profile/job pair,
calls the injected completion client, and validates the model's reply into an
:class:`LlmMatchAssessment`. Parsing is tolerant of the usual model noise
(code fences, leading prose) via the shared ``parse_json_object`` helper.

Failure policy: any output that cannot be turned into a valid assessment
(non-JSON, missing keys, out-of-range subscore, over-long rationale, no skills
subscore) is a *permanent* problem and raises :class:`MatchScoringParseError`. Transient
gateway failures are not caught here — they propagate as
``LLMGatewayError`` so the calling worker can distinguish them and autoretry.

The profile is expected to be already redacted (see :func:`redact_profile`);
this class does not strip contact fields itself.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from opencareerbazaar_ai.prompts import get_prompt
from opencareerbazaar_llm_gateway import CompletionClient
from opencareerbazaar_shared.json_parse import parse_json_object

from .contracts import LlmMatchAssessment

PROMPT_KEY = "matching/score_fit"

DEFAULT_DIMENSIONS_SPEC = (
    "- skills: how much of the work described in the job's title, description "
    "and skill list the candidate has the skills to do.\n"
    "- experience: whether the candidate's years and seniority in this same kind "
    "of work meet what the job asks for; years in another occupation do not "
    "count.\n"
    "- languages: whether the candidate covers the languages the job requires, "
    "at the required level.\n"
    "- location_remote: fit between the candidate's location and remote "
    "preference and the job's location and remote policy.\n"
    "- education: whether the candidate's education level and field meet the "
    "job's stated requirement.\n"
    "- salary_fit: overlap between the candidate's expected compensation and "
    "the job's stated salary range."
)
"""Data-driven description of the six dimensions, injected as ``dimensions_spec``.

Kept as a module constant so callers do not have to supply it; the dimension
set stays the single source of truth in :data:`opencareerbazaar_matching.DIMENSIONS`.
"""


class MatchScoringParseError(Exception):
    """The LLM reply could not be turned into a valid match assessment.

    Permanent by contract: retrying the same inputs produces the same failure,
    so the calling worker marks the outbox row failed without a Celery retry.
    """


@dataclass(frozen=True, slots=True)
class LlmMatchScore:
    """A validated assessment plus the prompt provenance that produced it."""

    assessment: LlmMatchAssessment
    prompt_key: str
    prompt_version: int


class LlmMatchScorer:
    """Stateless judge. Construct once with an injected client; score many."""

    def __init__(
        self,
        *,
        completion_client: CompletionClient,
        model: str,
        timeout_seconds: float | None = None,
    ) -> None:
        self._client = completion_client
        self._model = model
        self._timeout = timeout_seconds

    def score(
        self,
        *,
        profile: Mapping[str, Any],
        job: Mapping[str, Any],
        dimensions_spec: str = DEFAULT_DIMENSIONS_SPEC,
    ) -> LlmMatchScore:
        """Score ``profile`` against ``job`` and return the validated assessment.

        Args:
            profile: The redacted candidate profile as a JSON-serializable mapping.
            job: The job posting as a JSON-serializable mapping.
            dimensions_spec: Per-dimension descriptions injected into the prompt.

        Raises:
            MatchScoringParseError: The model output was not a valid assessment.
        """

        template = get_prompt(PROMPT_KEY)
        prompt = template.render(
            {
                "profile_json": _to_json(profile),
                "job_json": _to_json(job),
                "dimensions_spec": dimensions_spec,
            }
        )
        model = template.model or self._model
        text = self._client.complete_text(
            model=model, prompt=prompt, timeout_seconds=self._timeout
        )

        parsed = parse_json_object(text or "")
        if parsed is None:
            raise MatchScoringParseError("match scoring response was not a JSON object")
        try:
            assessment = LlmMatchAssessment.model_validate(parsed)
        except ValidationError as err:
            raise MatchScoringParseError(
                "match scoring response did not match the assessment schema"
            ) from err
        subscores = assessment.subscores
        if subscores.skills is None or subscores.experience is None:
            raise MatchScoringParseError(
                "match scoring response did not judge both skills and experience"
            )

        return LlmMatchScore(
            assessment=assessment,
            prompt_key=template.key,
            prompt_version=template.version,
        )


def _to_json(value: Mapping[str, Any]) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)


__all__ = [
    "DEFAULT_DIMENSIONS_SPEC",
    "PROMPT_KEY",
    "LlmMatchScore",
    "LlmMatchScorer",
    "MatchScoringParseError",
]
