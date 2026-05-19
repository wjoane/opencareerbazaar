# LLM labeling

Status: Planned.

## Role

The LLM labeling component generates match labels for job-profile pairs. These labels become supervised data for the ranking model.

## Architecture

```text
Profile ID + Job ID
  -> retrieve profile evidence
  -> retrieve job evidence
  -> build rubric prompt
  -> call LLM gateway
  -> validate structured JSON
  -> run evaluator checks
  -> store label
```

## Label schema

```json
{
  "overall_score": 82,
  "technical_fit": 88,
  "career_direction_fit": 90,
  "seniority_fit": 80,
  "location_fit": 100,
  "missing_requirements": ["LangGraph production experience"],
  "strong_matches": ["Python", "data-intensive systems"],
  "reasoning_summary": "Grounded explanation based on retrieved evidence."
}
```

## Recommended stack

- LangGraph for the labeling workflow.
- LangChain for prompt execution.
- LiteLLM for model access.
- Pydantic for strict schema validation.
- PostgreSQL for label storage.
- MLflow for prompt and model version tracking.

## Evaluation checks

- JSON validity.
- Score ranges.
- Required fields present.
- Evidence-grounded reasoning.
- Stable score under repeated calls.
- No unsupported assumptions about the user.
