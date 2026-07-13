# jobfitengine_matching

The pure (logic-only) core of the matching feature. It is ORM-free and
app-free: no SQLAlchemy, no `apps/api` imports. Everything stateful — the LLM
completion client, the model registry, database rows — is injected by the app
layer. Depends on `pydantic`, `jobfitengine-shared`, `jobfitengine-documents`
(for `ProfileData`), `jobfitengine-llm-gateway`, and `jobfitengine-ai`.

Today it owns the scoring contracts, the deterministic overall-score
computation, and profile redaction. The LLM scorer (M27-T3) and the ML layer —
feature extraction, training, inference, registry (M29) — are planned siblings.

The end-to-end scoring pipeline (backfill, dispatch, the outbox, the `matching`
Celery queue) and the full environment reference are documented in
[`docs/matching.md`](../../docs/matching.md).

## Contracts (`contracts.py`)

Six fit dimensions, fixed in canonical order by `DIMENSIONS`:
`skills`, `experience`, `languages`, `location_remote`, `education`,
`salary_fit`.

- `MatchSubscores` — each dimension is `float | None` in `[0, 1]`. `None` means
  the job posting does not state that dimension; it is dropped from the overall
  score, never treated as a zero.
- `LlmMatchAssessment(subscores, rationale)` — the validated LLM judge output.
  `rationale` is capped at `RATIONALE_MAX_LENGTH` (2000) characters.
- `MatchWeights` — six non-negative weights; at least one must be positive.

## Scoring (`scoring.py`)

`compute_overall(subscores, weights) -> Decimal` collapses the subscores into
one overall score: drop `None` and zero-weight dimensions, renormalize the
remaining weights, take the weighted average, and quantize to three decimal
places with `ROUND_HALF_UP`. All arithmetic uses `Decimal` (floats converted
via `str`) so results are deterministic.

Worked example — `skills=1.0` (weight `0.30`), `languages=0.5` (weight `0.15`),
all other dimensions `None`:

```
(0.30 * 1.0 + 0.15 * 0.5) / (0.30 + 0.15) = 0.375 / 0.45 = 0.833
```

`NoScorableDimensionsError` is raised when every dimension is `None`, or every
dimension that is present carries a zero weight.

## Redaction (`redaction.py`)

`redact_profile(data: ProfileData) -> dict` dumps the profile to a JSON-mode
dict with the contact identifiers `contact.name`, `contact.email`,
`contact.phone`, and `contact.links` removed. `contact.location` is kept (it
feeds the location/remote dimension) and every non-contact field is passed
through unchanged. This runs before any profile is sent to an external LLM
provider via the `free-llm-pool` route.
