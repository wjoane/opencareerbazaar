# Job matching

**Status:** In progress — M26 shipped (profile finalization + persisted match filter),
M27 shipped (LLM scoring pipeline), M28 shipped (matches read API, feedback
capture, and the `/matches` page), and M29 shipped (MLflow activation,
per-profile ridge training, model takeover of scoring). M30 is planned.

Matching turns a finished user profile into scored job recommendations. A user
freezes a profile into an immutable **finalized** state, attaches exactly one
structured filter over `job_clusters`, and the system produces a fit score
(0.00–1.00) for every filter-matching cluster — first with an LLM judge, then,
once enough labels exist, with a per-profile regression model bootstrapped from
those LLM labels. A `/matches` page surfaces scored jobs with per-dimension
breakdowns and rationale; user feedback (👍 / 👎 / dismiss) becomes high-weight
training labels.

The full design lives in
[`docs/specs/M26-M30-job-matching.md`](specs/M26-M30-job-matching.md); this
document is the living reference for the shipped behavior and grows one milestone
at a time. Sections for scoring, the matches UI, training/inference, and loop
hardening are placeholders until their milestones land — they are explicitly
marked **planned**.

## Milestones at a glance

| Milestone | Deliverable | State |
|---|---|---|
| M26 | Profile finalization lifecycle + one persisted match filter per profile (incl. the language filter) | Shipped |
| M27 | LLM scoring pipeline: outbox + `matching` Celery queue, prompt, worker, backfill + continuous dispatch | Shipped |
| M28 | `/matches` page, match read API, feedback capture | Shipped |
| M29 | MLflow activation, feature extraction, per-profile ridge training, model inference takeover | Shipped |
| M30 | Drift-triggered retraining, LLM trickle, admin observability, failure hardening | Planned |

## Profile lifecycle and finalization gating

A profile is the matching subject. It moves through a small lifecycle; matching
is gated on the terminal **finalized** state (enforced from M27), which is
immutable so a score always refers to a fixed profile snapshot.

```mermaid
stateDiagram-v2
    [*] --> empty: create / upload resume
    empty --> extracting: resume parsed, extraction enqueued
    extracting --> ready: extraction succeeded
    extracting --> extraction_failed: extraction error
    extraction_failed --> extracting: re-extract
    ready --> extracting: re-extract
    ready --> ready: manual edit (PATCH)
    ready --> finalized: POST /finalize
    finalized --> [*]: immutable (duplicate to iterate)
```

- **`empty` → `extracting`** — a resume upload (`POST /api/v1/resumes`) that
  parses successfully sets the profile to `extracting` and enqueues
  `extract_profile`.
- **`extracting` → `ready` / `extraction_failed`** — the extraction worker writes
  a `profile_versions` row and flips the profile to `ready`, or to
  `extraction_failed` on error.
- **`ready`** — the editable working state. `PATCH /api/v1/profiles/{id}` saves a
  manual edit as a new version (`source=manual_edit`) and keeps the profile
  `ready`; `POST /api/v1/profiles/{id}/extract` re-runs extraction.
- **`ready` → `finalized`** — `POST /api/v1/profiles/{id}/finalize` freezes the
  profile and stamps `finalized_at`. Only a `ready` profile can be finalized; any
  other status (including an already-finalized profile) returns **409**.
- **`finalized` is immutable** — `PATCH` and `POST /extract` on a finalized
  profile return **409** (`ProfileFinalizedError`). Immutability is enforced in
  the service layer, not just the UI.

### Duplicating to iterate

Because finalized profiles are immutable, iteration happens by duplicating:

- `POST /api/v1/profiles/{id}/duplicate` → **201** with the new profile.
- The copy is owned by the same user, named `"<name> (copy)"`, and starts
  `ready` (editable).
- It copies the source's latest version data as **version 1** with
  `source=manual_edit`, and copies the `profile_sources` links (so the copy is
  still tied to the original resumes).
- The original profile is untouched and stays finalized. Duplicate works on any
  profile that has at least one version; the primary use is iterating on a
  finalized one.

## Match filter

Each profile has **at most one** persisted, validated match filter — a
`ClusterFilters` document stored as JSONB in `profile_match_filters`
(one row per profile, `UNIQUE` on `profile_id`, `ON DELETE CASCADE`).

### Endpoints

All three are ownership-scoped (the profile must belong to the caller and not be
soft-deleted); a foreign or missing profile returns 404.

| Method | Path | Behavior |
|---|---|---|
| `GET` | `/api/v1/profiles/{profile_id}/match-filter` | Returns the stored filter; **404** when none is set; **422** when the stored document no longer validates (see [stored-filter validation](#stored-filter-validation)). |
| `PUT` | `/api/v1/profiles/{profile_id}/match-filter` | Upserts (replaces any existing row — no duplicates). Body is validated as `ClusterFilters`; an invalid filter returns **422**. Allowed regardless of finalization. |
| `DELETE` | `/api/v1/profiles/{profile_id}/match-filter` | Deletes the filter if present; **204**. Idempotent for an owned profile with no filter. |

`PUT` is allowed on any owned profile — a user can prepare a filter before
finalizing. Saving a filter only **triggers scoring** for finalized profiles;
that trigger is the backfill described in
[Scoring pipeline](#scoring-pipeline-m27) (shipped, M27).

### `ClusterFilters` shape

The match filter reuses the same `ClusterFilters` model as cluster browse
(`apps/api/app/schemas/clusters.py`), so browse and matching filter on the exact
same fields:

| Field | Type | Notes |
|---|---|---|
| `employment_type` | `list[EmploymentType]` | OR within the list |
| `seniority` | `list[Seniority]` | |
| `remote_policy` | `list[RemotePolicy]` | |
| `contract_term` | `list[ContractTerm]` | |
| `visa_sponsorship` | `list[VisaSponsorship]` | |
| `education_min` | `EducationLevel` | at-least, by education ordering |
| `salary_min` / `salary_max` | `Decimal` | |
| `salary_currency` | `str` | |
| `salary_period` | `SalaryPeriod` | |
| `country_iso2` | `list[str]` | OR within the list |
| `skills` / `skills_exclude` | `list[str]` | must not overlap (else **422**) |
| `languages` | `list[LanguageFilter]` | see [language filter](#language-filter) |
| `include_unknown` | `list[IncludeUnknownField]` | opt in to matching rows with unknown/NULL values, per field |

`PUT` stores `model_dump(mode="json", exclude_none=True)`, so the persisted JSONB
is always a valid `ClusterFilters` document.

### Filter edits versus scores

This is a deliberate design decision (spec decision #2), realized as scoring lands
in M27: **scores are keyed `(profile_id, cluster_id)` independently of the
filter.** The filter selects *which* clusters are in scope; it is not part of a
score's identity. The consequence:

- **Widening** the filter scores only the newly-in-scope (unscored) clusters — it
  never re-scores what was already scored.
- **Narrowing** the filter hides rows from the matches view but keeps their
  scores; re-widening surfaces them again without re-scoring.

Scoring and backfill on filter save ship in M27; the matches view is **planned
(M28)**. The filter model and its endpoints shipped in M26.

### Stored-filter validation

The stored filter re-parses strictly through `ClusterFilters` on every read. If a
future migration removes an enum value the persisted document depended on, the
read returns **422** ("re-save your match filter") rather than silently dropping
the unknown value and widening the filter. Strictness is preferred precisely
because a silently widened filter would score unwanted jobs.

## Language filter

`ClusterFilters.languages` filters clusters by their `job_cluster_languages` rows
(ISO 639-1 code + optional CEFR level). Each entry is a `LanguageFilter`:

- `language_iso639_1` — a two-letter code, lowercased and validated.
- `level` — an optional `CefrLevel` (`a1`, `a2`, `b1`, `b2`, `c1`, `c2`,
  `native`).

### Semantics: EXISTS / at-least

The filter is **EXISTS-based / at-least**, consistent with the country filter. A
cluster matches an entry when it has a `job_cluster_languages` row whose code
equals the requested code and — if the entry specifies a level — whose level is
**≥** the requested level in `CEFR_ORDER`
(`A1 < A2 < B1 < B2 < C1 < C2 < NATIVE`, defined once in
`jobfitengine_shared.enums`, so `native` ranks above `c2`).

- A `b2` filter matches clusters listing `b2`, `c1`, `c2`, or `native`; it does
  **not** match `a2`.
- Multiple requested languages **OR** together (any one matching is enough), same
  as `country_iso2`.

### `include_unknown: ["language"]`

Adding `language` to `include_unknown` additionally matches:

- clusters with **no** `job_cluster_languages` rows at all, and
- for a level-constrained entry, rows with the matching code but a **NULL** level.

### Deferred: coverage semantics

Whether a *candidate covers every language a job requires* is **not** a SQL
filter — the SQL filter answers "does any requested language match at the required
level". Coverage is deferred to the LLM-scored `languages` dimension (spec §3
non-goals), which lands with scoring in M27.

## Privacy and data egress

Matching sends profile and job data to an LLM. Two guarantees apply from the
scoring milestone onward, and both are surfaced to the user in the finalize
dialog:

- **Redaction.** `redact_profile` (`packages/matching`) strips exactly four
  contact identifiers — `contact.name`, `contact.email`, `contact.phone`, and
  `contact.links` — from the profile before it is sent to any LLM provider.
  `contact.location` is **kept** (it feeds the `location_remote` dimension), and
  every non-contact field passes through unchanged.
- **External egress.** The default model alias `free-llm-pool` routes through
  LiteLLM to **external providers** (OpenRouter / Gemini). Finalizing a profile
  therefore means a **redacted** copy of it — together with the job text — may be
  sent to an external LLM. Set `DEFAULT_CHAT_MODEL`, or the scoring-specific
  `MATCHING_LLM_MODEL`, to a local model such as `ollama/qwen3:4b` for fully local
  serving.

The redaction guarantee is enforced in code by the scoring worker as of M27 (it
calls `redact_profile` before every LLM call); the disclosure copy is present in
the finalize UI as of M26.

## Scoring pipeline (M27)

Scoring turns each in-scope `(profile_id, cluster_id)` pair into a persisted
`match_scores` row: six per-dimension subscores from an LLM judge and one
deterministic overall score. The pure logic — contracts, the overall-score
computation, and redaction — lives in `packages/matching`
(`jobfitengine-matching`); the app layer owns persistence, the outbox, and the
Celery worker.

### Six dimensions and default weights

An LLM judge (the `matching/score_fit` prompt, v1) returns one optional subscore
in `[0, 1]` per dimension. The overall score is a weighted average of the
applicable subscores. Weights are configurable; the defaults live in
`config.py` and **need not sum to 1** — they are renormalized at compute time
(see below), so the table below happens to sum to 1.00 only by convention.

| Dimension | Setting | Default weight |
|---|---|---|
| `skills` | `MATCHING_WEIGHT_SKILLS` | 0.30 |
| `experience` | `MATCHING_WEIGHT_EXPERIENCE` | 0.20 |
| `languages` | `MATCHING_WEIGHT_LANGUAGES` | 0.15 |
| `location_remote` | `MATCHING_WEIGHT_LOCATION_REMOTE` | 0.15 |
| `education` | `MATCHING_WEIGHT_EDUCATION` | 0.10 |
| `salary_fit` | `MATCHING_WEIGHT_SALARY_FIT` | 0.10 |

A subscore is `None` **only** when the job posting does not state that dimension
(the prompt forbids nulling for candidate-side absence). A `None` dimension is
dropped from the overall score — never treated as a zero.

### Null-drop and renormalization

`compute_overall(subscores, weights)` (`packages/matching/scoring.py`) collapses
the subscores into one overall score:

1. Drop every dimension whose subscore is `None`.
2. Drop every dimension whose weight is `0`.
3. Take the weighted average of what remains, **renormalizing** by the sum of the
   surviving weights so the result stays in `[0, 1]`.
4. Quantize to three decimal places with `ROUND_HALF_UP`.

All arithmetic uses `Decimal` (floats converted via `str`), so the same inputs
always yield the same 3-decimal result across machines. If **no** dimension is
both present and positively weighted, `NoScorableDimensionsError` is raised
rather than emitting a misleading zero.

**Worked example.** Suppose the job posting states no salary, so `salary_fit` is
`None`, and the judge returns:

| Dimension | Subscore | Default weight |
|---|---|---|
| `skills` | 0.9 | 0.30 |
| `experience` | 0.7 | 0.20 |
| `languages` | 0.6 | 0.15 |
| `location_remote` | 0.5 | 0.15 |
| `education` | 0.4 | 0.10 |
| `salary_fit` | *null (dropped)* | 0.10 |

The five surviving weights renormalize against their own sum
(`0.30 + 0.20 + 0.15 + 0.15 + 0.10 = 0.90`, the dropped `0.10` excluded):

```
weighted_sum = 0.30·0.9 + 0.20·0.7 + 0.15·0.6 + 0.15·0.5 + 0.10·0.4
             = 0.27 + 0.14 + 0.09 + 0.075 + 0.04
             = 0.615

overall      = 0.615 / 0.90 = 0.68333… → 0.683   (ROUND_HALF_UP, 3 decimals)
```

The overall score is **0.683**, not `0.615` — dropping `salary_fit` shrinks the
denominator, so the present dimensions carry proportionally more weight.

### Architecture: backfill, dispatch, and the outbox

Two triggers enqueue scoring work, both writing to the `match_scoring_jobs`
outbox (one row per `(profile_id, cluster_id)`, `UNIQUE` on the pair):

- **Filter-save backfill** — saving a match filter on a **finalized** profile
  enqueues the newest matching clusters, **newest-first**, capped at
  `MATCHING_PROFILE_SCORING_CAP` (default 500). This is a bounded one-shot so a
  fresh finalize does not stampede the queue.
- **Continuous dispatch tick** — a Celery beat task runs every
  `MATCHING_DISPATCH_INTERVAL_SECONDS` (default 300s), advancing a watermark over
  `enhancer_jobs.completed_at` (`match_dispatch_state`, a singleton) and enqueuing
  each newly enhanced cluster against every finalized profile's stored filter.
  The delta is **uncapped** — only backfill is bounded.

Enqueue follows the **persist-then-publish** outbox pattern: the
`match_scoring_jobs` row is committed first, then the `score_match` task is
published. The shared outbox drainer (M15) redrives stalled matching rows as a
safety net, so a lost broker message is retried rather than dropped.

The `score_match` worker (`apps/api/app/workers/matching_tasks.py`, queue
`matching`) redacts the profile (see [Privacy](#privacy-and-data-egress)), calls
the judge via `MATCHING_LLM_MODEL`, computes the overall score, and upserts the
`match_scores` row. Transient failures autoretry; permanent failures mark the
outbox row `skipped` or `failed`. **A row whose `source` is already `feedback`
is never overwritten** — user labels outrank machine scores.

### Operations: the `matching` Celery queue

Scoring runs on a dedicated `matching` Celery queue. The default worker in
`docker-compose.yml` now lists it among its queues:

```
celery -A app.workers.celery_app worker \
  --queues ingestion,normalization,enhancement,deduplication,documents,matching
```

An operator running a custom worker command must include `matching` in
`--queues`, or scoring jobs will queue without ever being consumed.

### Environment reference

| Variable | Default | Meaning |
|---|---|---|
| `MATCHING_LLM_MODEL` | *(empty)* | Model alias for the judge. Empty falls back to `DEFAULT_CHAT_MODEL` (`free-llm-pool`, external). Set to e.g. `ollama/qwen3:4b` for local scoring. |
| `MATCHING_WEIGHT_SKILLS` | `0.30` | Weight of the `skills` dimension. |
| `MATCHING_WEIGHT_EXPERIENCE` | `0.20` | Weight of the `experience` dimension. |
| `MATCHING_WEIGHT_LANGUAGES` | `0.15` | Weight of the `languages` dimension. |
| `MATCHING_WEIGHT_LOCATION_REMOTE` | `0.15` | Weight of the `location_remote` dimension. |
| `MATCHING_WEIGHT_EDUCATION` | `0.10` | Weight of the `education` dimension. |
| `MATCHING_WEIGHT_SALARY_FIT` | `0.10` | Weight of the `salary_fit` dimension. |
| `MATCHING_JOB_DESCRIPTION_MAX_CHARS` | `8000` | Job description text is truncated to this many characters before scoring. |
| `MATCHING_PROFILE_SCORING_CAP` | `500` | Max newest clusters a filter-save backfill enqueues. The dispatch tick is uncapped. |
| `MATCHING_DISPATCH_INTERVAL_SECONDS` | `300` | Beat interval for the continuous dispatch tick. |
| `LOG_MATCHING_LEVEL` | `INFO` | Log level for the `matching` component (falls back to `LOG_LEVEL`). |

See spec §7 and §12.

## Matches page and feedback (M28)

M28 surfaces the persisted `match_scores` rows: a read API for a profile's scored
clusters and their stats, a feedback endpoint that turns 👍 / 👎 / dismiss into
high-weight labels, and a `/matches` page that partitions results around a
display threshold. Every endpoint is ownership-scoped exactly like the
match-filter routes — the profile must belong to the caller and not be
soft-deleted, else **404**.

### Matches API reference

All three endpoints hang off `/api/v1/profiles/{profile_id}` and require an
authenticated session.

#### `GET /api/v1/profiles/{profile_id}/matches`

Lists the profile's scored clusters, filter-scoped and paginated.

| Query param | Type | Default | Notes |
|---|---|---|---|
| `include_dismissed` | `bool` | `false` | When `false`, rows whose `feedback` is `dismissed` are excluded. |
| `limit` | `int` | `20` | `ge=1`, `le=100`. |
| `offset` | `int` | `0` | `ge=0`. |

The response is a `MatchListResponse`:

| Field | Type | Meaning |
|---|---|---|
| `total` | `int` | Count of matching rows before pagination (after filter scoping and the dismissed exclusion). |
| `limit` / `offset` | `int` | Echo of the applied page. |
| `threshold` | `float` | `settings.matching_display_threshold` (see [threshold behavior](#display-threshold)). Display-only — it never filters the rows. |
| `items` | `list[MatchItem]` | The scored clusters. |

Each `MatchItem` is a full `ClusterSummary` (reusing the browse schema) plus the
`match_scores` fields for the pair: `score` (`Decimal`, 3 decimals), `subscores`
(the per-dimension object, or `null`), `rationale` (`str` or `null`), `source`
(`llm` / `model` / `feedback`), `feedback` (`up` / `down` / `dismissed` or
`null`), and `scored_at`.

**List semantics** ([`MatchQueryService`](../apps/api/app/services/matching/query_service.py)):

- The profile's **current** stored filter is re-applied at read time via
  `apply_cluster_filters`. Narrowing the filter **hides** rows from the page while
  the underlying `match_scores` rows persist; a later widen re-surfaces them
  without re-scoring (spec decision #2, mirrored in
  [Filter edits versus scores](#filter-edits-versus-scores)).
- A profile with **no** stored filter row applies no filter and shows every scored
  cluster (a `None` filter is a no-op).
- A stored filter that no longer validates against `ClusterFilters` (enum drift)
  returns **422** — the same strictness as the match-filter read, because listing
  against a silently widened filter would surface scores the user can no longer
  express as a filter.
- Rows are ordered **`score DESC, scored_at DESC`**.

Errors: **404** (foreign/missing/deleted profile), **422** (stored filter no
longer valid; detail `"Stored match filter is no longer valid; please re-save
your match filter"`).

#### `GET /api/v1/profiles/{profile_id}/matches/stats`

Returns a `MatchStatsResponse` for the profile:

| Field | Type | Source |
|---|---|---|
| `scored` | `int` | Count of persisted `match_scores` rows. |
| `pending` | `int` | `match_scoring_jobs` outbox rows in status `queued` **or** `in_progress`. |
| `failed` | `int` | `match_scoring_jobs` outbox rows in status `failed`. |
| `by_source` | `dict[str, int]` | Persisted scores grouped by `source` (`llm` / `model` / `feedback`). |

Errors: **404** for a foreign/missing/deleted profile.

#### `POST /api/v1/profiles/{profile_id}/matches/{cluster_id}/feedback`

Sets or clears feedback on one score. Body:

```json
{ "feedback": "up" | "down" | "dismissed" | null }
```

The response is a `MatchFeedbackResponse` — deliberately lighter than a
`MatchItem` (no cluster summary): `profile_id`, `cluster_id`, `score`, `source`,
`feedback`, `feedback_at`, `scored_at`. The `/matches` UI needs only the mutated
score fields to reconcile its optimistic update.

Errors:

| Status | Condition | Detail |
|---|---|---|
| **404** | Foreign/missing/deleted profile | `Profile not found` |
| **404** | No `match_scores` row for the `(profile, cluster)` pair | `Match score not found` |
| **409** | Clearing a score whose `subscores` is `NULL` (nothing to recompute from) | `Cannot clear feedback: no subscores to recompute the score from` |
| **409** | Clearing recomputes but no dimension is both present and positively weighted (`NoScorableDimensionsError`) | `Cannot clear feedback: preserved subscores have no scorable dimension` |

### Feedback semantics

Feedback is a per-score provenance override, handled by
[`MatchFeedbackService`](../apps/api/app/services/matching/feedback_service.py).

**Setting 👍 / 👎 / dismiss** overwrites the stored `score` and stamps the
provenance:

| Feedback | New `score` | `source` |
|---|---|---|
| `up` | `1.000` | `feedback` |
| `down` | `0.000` | `feedback` |
| `dismissed` | `0.000` | `feedback` |

It also records `feedback` and `feedback_at`. **`subscores` and `rationale` are
never modified** — they are preserved so a later clear can recompute the original
overall. Because the score row is now `source=feedback`, the scoring worker will
**never overwrite it**: user labels outrank machine scores (see
[the scoring architecture](#architecture-backfill-dispatch-and-the-outbox)).

**Clearing** (`feedback: null`) restores the machine score:

1. If `subscores` is `NULL`, raise `SubscoresUnavailableError` → **409** (there is
   nothing to recompute from — this only happens for a score that was
   feedback-only from the start).
2. Otherwise recompute the overall from the **preserved** `subscores` via
   `compute_overall` with the **current** weights (so a weight change since the
   original scoring is reflected on restore), applying the same null-drop /
   renormalization rule as [scoring](#null-drop-and-renormalization).
3. Restore `source` to the machine origin: **`model`** when the row's
   `model_version_id` is set (the score came from a per-profile model, M29),
   otherwise **`llm`**. Note the [model-row subscores caveat](#model-row-subscores-caveat):
   for a model row the recomputed value is a weighted fit-feature average, not
   the original prediction — the daily trickle or next retrain (M30) corrects it.
4. Clear `feedback` and `feedback_at`.

**Idempotent replay.** Re-applying the state a row is already in is a no-op — it
does not bump `updated_at` and returns the unchanged row: setting the same
feedback again, or clearing a row that already has no feedback.

### Display threshold

`MATCHING_DISPLAY_THRESHOLD` (`settings.matching_display_threshold`, default
**0.60**) is a **display-only** cut. It is returned as `threshold` on the list
response and **never filters rows server-side** — the API always returns every
scored, filter-matching, non-dismissed row and lets the client decide how to
present them.

The `/matches` UI partitions the returned items into an above-threshold section
and a below-threshold section separated by a labelled divider (each section stays
sorted by score, since the API already orders by score). A `?threshold=<n>` URL
parameter overrides the server default per view (a finite value in `[0, 1]`;
anything else falls back to the response `threshold`). Changing the threshold only
re-partitions the already-fetched rows — it triggers no refetch and no
server-side filtering.

| Variable | Default | Meaning |
|---|---|---|
| `MATCHING_DISPLAY_THRESHOLD` | `0.60` | Display-only cutoff returned on the matches list response; the UI partitions above/below it and honors a `?threshold=` override. Never filters server-side. |

## Training and inference (M29)

Once a profile accumulates enough LLM-scored (and feedback) labels, a
per-profile **ridge regression** model is trained from them and takes over
scoring from the LLM. The pure ML layer — feature extraction, training,
inference, and the MLflow registry calls — lives in `packages/matching`
(ORM-free, clients injected); the app side owns label assembly, the
`match_models` registry table, and the Celery task
(`apps/api/app/services/matching/training_service.py`,
`apps/api/app/workers/matching_tasks.py::train_match_model`).

### Model lifecycle

Each training attempt is one row in `match_models`, moving through a native
enum status:

```mermaid
stateDiagram-v2
    [*] --> candidate: train_match_model starts (row committed first)
    candidate --> active: won the quality gate (or no incumbent)
    candidate --> rejected: too few labels / training failed / lost the gate
    active --> retired: superseded by a newer active model
    retired --> [*]
    rejected --> [*]
```

- The **`candidate`** row is inserted and committed at task start. This is the
  duplicate-train guard: a second run finding a candidate younger than **1 h**
  skips instead of training concurrently. A crashed run leaves a stale
  candidate that simply ages out of the window; every *handled* failure marks
  its candidate `rejected`.
- At most **one `active` model per profile**, enforced by a partial unique
  index (`uq_match_models_active_per_profile`). Activation is transactional:
  the incumbent flips `active → retired` before the candidate flips
  `candidate → active`, in one commit.
- Rejected candidates keep their `mlflow_run_id` and holdout metrics — a lost
  gate is still an inspectable MLflow run.

### First-train trigger

The continuous dispatch tick (M27) also runs the first-train check: every
finalized, non-deleted profile with a stored filter, **no active model**, no
candidate inside the guard window, and at least
`MATCHING_MIN_TRAINING_LABELS` (default 100) `match_scores` rows gets a
`train_match_model` task enqueued (queue `matching`). Retrains after the first
model are **drift-driven** and land in M30.

### Labels and training

Every `match_scores` row of the profile becomes one training example:
`label = score`, and the example counts as **feedback** when `source =
feedback` or `feedback` is set. Feedback examples carry
`MATCHING_FEEDBACK_SAMPLE_WEIGHT` (default 5.0) as their ridge
`sample_weight`, so user judgments outweigh bootstrap LLM labels in the fit.

The trainer (`RidgeMatchTrainer`) splits labels into ~80/20 train/holdout
**deterministically** — holdout membership is a hash of `cluster_id`, so the
same labels always split the same way — fits `tfidf_structured_v1` features
(TF-IDF word + char n-grams over title+description, hstacked with six dense
fit-features) plus `Ridge(alpha=1.0)`, and reports holdout **MAE** and **R²**.
The run is logged to MLflow (params, metrics, and the pickled pipeline as the
artifact) and the returned `run_id` / `model_uri` land on the `match_models`
row.

### Quality gate

A candidate never silently replaces a better incumbent. When the profile
already has an active model, the incumbent's pipeline is loaded from MLflow
and evaluated **on the candidate's own holdout**; the candidate wins iff

```
candidate_mae <= incumbent_mae + MATCHING_RETRAIN_MAE_TOLERANCE   (default 0.0)
```

The loser is `rejected`. If the incumbent cannot be loaded during the gate
(registry outage), the **candidate is rejected** and the incumbent stays
active — an outage must never activate an ungated model. (The scoring-time
fallback is the opposite direction: see below.)

### Model takeover in `score_match`

Once a profile has an active model, the `score_match` worker scores with it
instead of the LLM:

- The predictor is loaded through a **bounded per-process LRU cache**
  (`MATCHING_MODEL_CACHE_SIZE`, default 8), keyed by the `match_models` row id
  — a retrain activates a *new* row, so the cache can never serve a stale
  artifact.
- Model-path rows are written with `source = model`, `model_version_id`
  pointing at the active row, the six fit-feature values as `subscores`, and
  `rationale` / prompt fields NULL. Predictions are clipped to `[0, 1]` and
  quantized to 3 decimals, same as the LLM path.
- **Fallback:** if the predictor cannot be loaded (MLflow or MinIO down), the
  worker logs a warning and scores with the **LLM path** instead — a registry
  outage must not poison the scoring queue.
- Feedback rows are still never overwritten, on either path.

#### Model-row subscores caveat

LLM-row `subscores` are per-dimension **judgments** from the judge prompt.
Model-row `subscores` are the six **code-computed fit-features**
(skills overlap, experience fit, language fit, location/remote fit, education
fit, salary overlap) for the scored job — stored for transparency, but *not*
LLM judgments and *not* the inputs the overall score was averaged from (the
model's prediction is the score). Consequence: clearing feedback on a
model-scored row recomputes a weighted fit-feature average, not the original
prediction; the daily LLM trickle or the next retrain (M30) corrects it.

### The extractor seam

Feature extraction sits behind the `FeatureExtractor` Protocol
(`packages/matching/src/jobfitengine_matching/features.py`): `name`,
`fit(profile, jobs)`, `transform(jobs) -> sparse matrix`. `tfidf_structured_v1`
is the only implementation today. To add an embeddings extractor later:

1. Implement the Protocol in `packages/matching` (new `name`, e.g.
   `embeddings_v1`), keeping clients injected — no direct model-provider calls.
2. Have the trainer use it; the extractor name is logged to MLflow and stored
   on `match_models.feature_extractor`, so old rows remain interpretable.
3. Nothing else changes: the pipeline object (profile + extractor + regressor)
   is pickled whole, so inference and the registry are extractor-agnostic.

### Environment reference (M29)

| Variable | Default | Meaning |
|---|---|---|
| `MATCHING_MIN_TRAINING_LABELS` | `100` | Labels needed before the first train is triggered (also the floor inside the task). |
| `MATCHING_FEEDBACK_SAMPLE_WEIGHT` | `5.0` | Ridge `sample_weight` for feedback-bearing labels. |
| `MATCHING_RETRAIN_MAE_TOLERANCE` | `0.0` | Quality-gate slack added to the incumbent's MAE. |
| `MATCHING_MODEL_CACHE_SIZE` | `8` | Loaded predictors kept per worker process (LRU). |
| `MLFLOW_TRACKING_URI` | `http://mlflow:5000` | Tracking server used for logging runs and resolving `runs:/…` artifacts. |
| `MLFLOW_POSTGRES_DB` / `_USER` / `_PASSWORD` | — | MLflow's tracking database (created by the postgres init script). |

The **worker** compose service additionally maps `MLFLOW_S3_ENDPOINT_URL` and
`AWS_*` from the `S3_*` values: MLflow artifacts are uploaded/downloaded by the
*client's* boto3 directly against MinIO, not proxied through the tracking
server. An operator running workers outside compose must provide the same
variables.

### MLflow tracking backend (M29-T1)

The `mlflow` compose service is first-class as of M29-T1: it starts with
`make dev-up`, stores tracking data in a dedicated Postgres database
(`MLFLOW_POSTGRES_DB` / `MLFLOW_POSTGRES_USER` / `MLFLOW_POSTGRES_PASSWORD`,
mirrored in `.env-example`), and writes artifacts to the MinIO models bucket
(`MLFLOW_ARTIFACT_ROOT`). The database is created by
`infra/postgres/init/02-mlflow.sh`.

**Caveat — existing deployments.** Postgres runs `/docker-entrypoint-initdb.d`
scripts **only when the data volume is empty**, so any deployment that predates
M29 already has a populated volume and the mlflow user/database will *not* be
created automatically. Run the init script once by hand (it reads the
`MLFLOW_POSTGRES_*` values already present in the container's environment):

```bash
docker compose exec postgres /docker-entrypoint-initdb.d/02-mlflow.sh
```

The previous parked service used a SQLite store on the `mlflow_data` volume;
that volume is retired without migration — this repo is pre-production and no
tracking data existed.

**Smoke test.** Verify the Postgres backend and the MinIO artifact path
end-to-end from the api container:

```bash
docker compose exec api python - <<'PY'
import mlflow
mlflow.set_tracking_uri("http://mlflow:5000")
mlflow.set_experiment("smoke")
with mlflow.start_run() as run:
    mlflow.log_param("smoke", 1)
    mlflow.log_metric("value", 0.5)
    mlflow.log_text("hello", "smoke.txt")
print("run:", run.info.run_id)
PY
```

Then confirm the run appears in the MLflow UI (<http://localhost:5000>) and the
artifact landed under the models bucket in MinIO
(<http://localhost:9001>, path `mlflow/<experiment_id>/<run_id>/artifacts/`).
A failure at `log_text` with an S3 error means the `AWS_*` /
`MLFLOW_S3_ENDPOINT_URL` mapping is wrong or the bucket is missing.

## Loop hardening — planned (M30)

Drift-triggered retraining, the daily LLM trickle, admin observability, and the
failure-mode contracts (poison-message handling, MLflow-outage degradation) land
in **M30**, along with the end-to-end operational runbook. See spec §10.

## Configuration

M26 introduced **no new environment variables**. M27 adds the scoring
configuration — `MATCHING_LLM_MODEL`, the six `MATCHING_WEIGHT_*` weights,
`MATCHING_JOB_DESCRIPTION_MAX_CHARS`, `MATCHING_PROFILE_SCORING_CAP`,
`MATCHING_DISPATCH_INTERVAL_SECONDS`, and `LOG_MATCHING_LEVEL` — documented in
the [scoring environment reference](#environment-reference) above and mirrored in
`.env-example`. M28 adds one variable — `MATCHING_DISPLAY_THRESHOLD` (default
`0.60`), documented under [Display threshold](#display-threshold) and likewise
mirrored in `.env-example`. M29 adds the training/inference group —
`MATCHING_MIN_TRAINING_LABELS`, `MATCHING_FEEDBACK_SAMPLE_WEIGHT`,
`MATCHING_RETRAIN_MAE_TOLERANCE`, `MATCHING_MODEL_CACHE_SIZE`, and the
`MLFLOW_POSTGRES_*` group (DB, USER, PASSWORD) — documented under
[Training and inference](#environment-reference-m29) and mirrored in
`.env-example`; the full table is in spec §12.
