"""Parser tests for :class:`LlmMatchScorer`.

These assert the parsing/validation contract only. They deliberately do NOT
depend on the wording of the ``matching/score_fit`` prompt: the fake client
returns its canned reply regardless of the prompt text, and the profile/job
inputs are arbitrary placeholders. Prompt wording is covered by the ai-package
loader test.
"""

from __future__ import annotations

import json

import pytest
from opencareerbazaar_llm_gateway import DeterministicFakeCompletionClient

from opencareerbazaar_matching import (
    LlmMatchScore,
    LlmMatchScorer,
    MatchScoringParseError,
)

_PROFILE: dict[str, object] = {"summary": "backend engineer", "skills": ["python"]}
_JOB: dict[str, object] = {"title": "Backend Engineer", "skills": ["python", "sql"]}


def _scorer(response: str) -> LlmMatchScorer:
    client = DeterministicFakeCompletionClient(default_response=response)
    return LlmMatchScorer(completion_client=client, model="test-model")


def _score(response: str) -> LlmMatchScore:
    return _scorer(response).score(profile=_PROFILE, job=_JOB)


def test_happy_path_returns_assessment_and_provenance() -> None:
    response = (
        '{"subscores": {"skills": 0.8, "experience": 0.6, "languages": 0.5, '
        '"location_remote": 0.7, "education": 0.4, "salary_fit": 0.9}, '
        '"rationale": "Strong Python overlap with the required stack."}'
    )

    result = _score(response)

    assert result.assessment.subscores.skills == 0.8
    assert result.assessment.subscores.salary_fit == 0.9
    assert result.assessment.rationale.startswith("Strong Python overlap")
    assert result.prompt_key == "matching/score_fit"
    assert result.prompt_version == 2


def test_fenced_json_is_parsed() -> None:
    response = (
        "```json\n"
        '{"subscores": {"skills": 0.5, "experience": 0.4}, "rationale": "Partial match."}\n'
        "```"
    )

    result = _score(response)

    assert result.assessment.subscores.skills == 0.5
    assert result.assessment.subscores.experience == 0.4


def test_leading_prose_before_json_is_parsed() -> None:
    response = (
        "Here is my assessment of the candidate:\n"
        '{"subscores": {"skills": 0.3, "experience": 0.2}, "rationale": "Weak overlap."}'
    )

    result = _score(response)

    assert result.assessment.subscores.skills == 0.3


def test_null_dimensions_preserved_as_none() -> None:
    response = (
        '{"subscores": {"skills": 0.9, "experience": 0.7, "salary_fit": null}, '
        '"rationale": "Salary not stated in the posting."}'
    )

    result = _score(response)

    assert result.assessment.subscores.skills == 0.9
    assert result.assessment.subscores.salary_fit is None
    assert result.assessment.subscores.education is None


@pytest.mark.parametrize("missing", ["skills", "experience"])
def test_missing_core_judgement_raises_parse_error(missing: str) -> None:
    """Without both, an unrelated job could rank on location or language alone."""
    subscores: dict[str, float | None] = {
        "skills": 0.2,
        "experience": 0.2,
        "location_remote": 1.0,
        missing: None,
    }
    response = json.dumps({"subscores": subscores, "rationale": "Not stated."})

    with pytest.raises(MatchScoringParseError, match="skills and experience"):
        _score(response)


def test_out_of_range_subscore_raises_parse_error() -> None:
    response = '{"subscores": {"skills": 1.5, "experience": 0.5}, "rationale": "Overshoot."}'

    with pytest.raises(MatchScoringParseError):
        _score(response)


def test_non_json_response_raises_parse_error() -> None:
    response = "I am unable to assess this candidate."

    with pytest.raises(MatchScoringParseError):
        _score(response)


def test_missing_required_key_raises_parse_error() -> None:
    response = '{"subscores": {"skills": 0.5, "experience": 0.5}}'

    with pytest.raises(MatchScoringParseError):
        _score(response)


def test_rationale_over_cap_raises_parse_error() -> None:
    rationale = "x" * 2001
    response = '{"subscores": {"skills": 0.5, "experience": 0.5}, "rationale": "' + rationale + '"}'

    with pytest.raises(MatchScoringParseError):
        _score(response)
