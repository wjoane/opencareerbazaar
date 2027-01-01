# opencareerbazaar_matching

The pure (logic-only) core of the matching feature. It is ORM-free and
app-free: no SQLAlchemy, no `apps/api` imports. Everything stateful — the LLM
completion client, the model registry, database rows — is injected by the app
layer. Depends on `pydantic`, `opencareerbazaar-shared`, `opencareerbazaar-documents`
(for `ProfileData`), `opencareerbazaar-llm-gateway`, and `opencareerbazaar-ai`.

It owns the scoring contracts, the deterministic overall-score computation,
profile redaction, the LLM scorer, and — since M29 — the pure-ML layer:
feature extraction, per-profile ridge training, inference, and the MLflow
registry boundary.

> **Worker-image size.** M29 adds the repo's first ML dependencies —
> `numpy`, `scipy`, `scikit-learn`, and the `mlflow` client — to this package.
> Because the shared api/worker image installs `/packages/matching`, these land
> in every api and worker container and grow the image by roughly
> **0.7 GB** (measured 2.14 GB → 2.83 GB; scikit-learn + scipy + numpy and the
> mlflow client with its transitive deps dominate). Rebuild after pulling M29:
> `docker-compose -f docker-compose.yml -f docker-compose.dev.yml build api`.
> The fitted artifacts themselves (ridge + TF-IDF) are small (MBs) and the
> in-process predictor cache is bounded (`MATCHING_MODEL_CACHE_SIZE`).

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

## ML layer (`features.py`, `training.py`, `inference.py`, `registry.py`)

The per-profile regression model that takes over scoring once enough labels
exist. `JobDoc` / `ProfileDoc` (in `contracts.py`) are ORM-free views the app
builds from cluster and profile rows; nothing here imports SQLAlchemy.

### Fit-features (`compute_fit_features`)

Six dense, code-computed signals — one per `DIMENSIONS` name, so they line up
with `MatchSubscores`. Each is in `[0, 1]`, higher is a better fit, and returns
a **neutral `0.5`** when either side does not state the dimension (mirroring the
LLM judge's "`null` when unstated" rule as a value a regressor can consume).
Meeting or exceeding a requirement saturates at `1.0`; overqualification is
never penalized.

| Feature | Formula (neutral `0.5` when the job or profile is silent) |
|---|---|
| `skills` | `|profile.skills ∩ job.skills| / |job.skills|` (case-insensitive); `0.0` if the profile lists none |
| `experience` | `clip(profile.years_experience / job.experience_min_years, 0, 1)`; `1.0` when the minimum is `0` |
| `languages` | mean over each required job language of `clip(candidate_rank / required_rank, 0, 1)` using the shared `CEFR_ORDER`; a required language the candidate lacks contributes `0` |
| `location_remote` | `1.0` if the job is remote, or the candidate's country is in the job's countries; hybrid + no match → `0.5` if `open_to_remote` else `0.0`; onsite + no match → `0.0` |
| `education` | `clip(candidate_rank / required_rank, 0, 1)` using the shared `EDUCATION_ORDER`; `1.0` when the requirement is `none` |
| `salary_fit` | `clip(offered / profile.desired_salary_min, 0, 1)` where `offered = salary_max or salary_min` |

The language and education ranks come from `CEFR_ORDER` / `EDUCATION_ORDER` in
`opencareerbazaar_shared.enums` — the **same** ordering the SQL cluster filters use,
so a model ranks levels identically to the filter that selected the job.

### Extractor seam (`FeatureExtractor`)

`FeatureExtractor` is a Protocol (`name`, `fit(profile, jobs)`,
`transform(jobs) -> sparse matrix`). `TfidfStructuredExtractor`
(`name="tfidf_structured_v1"`) fits two `TfidfVectorizer`s over
`title + "\n" + description` — word 1–2 grams and `char_wb` 3–5 grams — on the
**training jobs only** (no holdout leakage), then `hstack`s them with the six
dense fit-features. An embeddings extractor is a later drop-in behind the same
Protocol.

### Training (`RidgeMatchTrainer`)

`Ridge(alpha=1.0)` over the extractor output. The holdout split is a pure
function of `cluster_id` (SHA-256 bucket, ~80/20), so held-out MAE / R² are
reproducible without a random seed and independent of example order. Feedback
labels get a higher `sample_weight` (`feedback_sample_weight`, default `5.0`)
so the fit moves toward observed user judgments. `train()` returns a fitted,
serializable `MatchPipeline` plus the metrics.

### Inference (`MatchPredictor`)

Wraps a `MatchPipeline`. Predictions are clamped to `[0, 1]` and quantized to
three decimals (matching the `NUMERIC(4,3)` score column). Each prediction also
carries the six fit-feature values as its `subscores`. **These are code-computed
fit signals, not model judgments** — the caveat that distinguishes model-row
subscores from LLM subscores.

### Registry (`registry.py`)

`log_training_result(...)` logs one MLflow run (params: extractor name, alpha,
label counts; metrics: MAE / R²; artifact: the pickled pipeline) and returns its
`run_id` / `model_uri`. `load_pipeline(model_uri)` resolves that URI back to the
live `MatchPipeline`. `mlflow` is imported lazily inside these functions so the
scoring/redaction import path stays light.
