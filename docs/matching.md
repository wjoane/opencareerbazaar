# Job matching

**Status:** Shipped (M26–M30). M26 (profile finalization + persisted match
filter), M27 (LLM scoring pipeline), M28 (matches read API, feedback capture,
and the `/matches` page), M29 (MLflow activation, per-profile ridge training,
model takeover of scoring), and M30 (drift-triggered retraining, the daily LLM
trickle, admin observability, and failure hardening) are all shipped.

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
document is the living reference for the shipped behavior. The
[end-to-end lifecycle](#end-to-end-lifecycle) narrative ties the milestones
together, the [configuration reference](#configuration-reference) mirrors spec
§12, and the [operational runbook](#operational-runbook) covers the loop's four
failure modes.

## Milestones at a glance

| Milestone | Deliverable | State |
|---|---|---|
| M26 | Profile finalization lifecycle + one persisted match filter per profile (incl. the language filter) | Shipped |
| M27 | LLM scoring pipeline: outbox + `matching` Celery queue, prompt, worker, backfill + continuous dispatch | Shipped |
| M28 | `/matches` page, match read API, feedback capture | Shipped |
| M29 | MLflow activation, feature extraction, per-profile ridge training, model inference takeover | Shipped |
| M30 | Drift-triggered retraining, LLM trickle, admin observability, failure hardening | Shipped |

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
- **Enqueue failure** — if the broker is unreachable the resume is already
  stored, so the upload is not rolled back: the profile is marked
  `extraction_failed` and the request returns **503**. That is the only status
  the re-extract endpoint and the UI's retry action work from, so the profile
  is never stranded in `extracting`.
- **`ready`** — the editable working state. `PATCH /api/v1/profiles/{id}` saves a
  manual edit as a new version (`source=manual_edit`) and keeps the profile
  `ready`. Work experience dates must be `YYYY-MM` or `YYYY`, otherwise it returns
  **422**. `POST /api/v1/profiles/{id}/extract` re-runs extraction.
- **`ready` → `finalized`** — `POST /api/v1/profiles/{id}/finalize` freezes the
  profile and stamps `finalized_at`. Only a `ready` profile can be finalized; any
  other status (including an already-finalized profile) returns **409**.
- **`finalized` is immutable** — `PATCH`, `POST /extract` and a resume upload
  into a finalized profile return **409** (`ProfileFinalizedError`). Immutability
  is enforced in the service layer, not just the UI. The result of an extraction
  that is still running when the profile is finalized or deleted is discarded.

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

### Deleting

`DELETE /api/v1/profiles/{id}` → **204**, in any status, from **Delete profile**
on `/profile`. The profile, its matches and every resume no other profile uses
disappear from the application. Duplicates share their source's resumes, so a
shared resume stays until its last profile is deleted.

This is a **soft delete**: the rows, the parsed text and the original file in the
documents bucket are kept, only marked with `deleted_at`. Erasing them for good
is not implemented.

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
| `q` | `str` | keywords; each word must occur in the title or description |
| `portal_ids` | `list[str]` | jobs found on at least one of these portals |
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
`opencareerbazaar_shared.enums`, so `native` ranks above `c2`).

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

Extraction is not redacted: turning an uploaded resume into a profile sends its
**full text**, contact details included, through the same model gateway. The
upload card discloses this before a file is chosen.

The redaction guarantee is enforced in code by the scoring worker as of M27 (it
calls `redact_profile` before every LLM call); the disclosure copy is present in
the finalize UI as of M26.

## Scoring pipeline (M27)

Scoring turns each in-scope `(profile_id, cluster_id)` pair into a persisted
`match_scores` row: six per-dimension subscores from an LLM judge and one
deterministic overall score. The pure logic — contracts, the overall-score
computation, and redaction — lives in `packages/matching`
(`opencareerbazaar-matching`); the app layer owns persistence, the outbox, and the
Celery worker.

### Six dimensions and default weights

An LLM judge (the `matching/score_fit` prompt, v2) returns one subscore in
`[0, 1]` per dimension. The overall score is a weighted average of the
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

`skills` and `experience` measure whether the job is work the candidate actually
does, judged from the title and description as well as the structured fields. The
prompt asks for a number on both in every case and caps them at 0.2 for a
different occupation; a reply without either subscore is rejected as invalid, so a
job can never rank on location or language alone. An empty structured field means
the posting was not parsed for it, not that the job requires nothing.

The other subscores are `None` **only** when the job posting does not state that
dimension (the prompt forbids nulling for candidate-side absence). A `None`
dimension is dropped from the overall score — never treated as a zero.

Scores written by prompt v1 (`match_scores.prompt_version = 1`) overrate unrelated
jobs and are not updated automatically. They are also training labels, so reset
affected profiles with the re-bootstrap SQL in the operator runbook below.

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
  fresh finalize does not stampede the queue. The outbox rows are written while
  the filter is saved, so the jobs count as pending even if no worker runs.
- **Continuous dispatch tick** — a Celery beat task runs every
  `MATCHING_DISPATCH_INTERVAL_SECONDS` (default 300s), advancing a watermark over
  `enhancer_jobs.completed_at` (`match_dispatch_state`, a singleton) and enqueuing
  each newly enhanced cluster against every finalized profile's stored filter.
  The delta is **uncapped** — only backfill is bounded.

Enqueue follows the **persist-then-publish** outbox pattern: the
`match_scoring_jobs` row is committed first, then the `score_match` task is
published. The shared outbox drainer (M15) redrives stalled matching rows as a
safety net, so a lost broker message is retried rather than dropped. When the
broker is down, saving a filter still succeeds and the drainer publishes the rows.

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
`train_match_model` task enqueued (queue `matching`). After a rejected model it waits
for enough new labels (see [Quality gate](#quality-gate)). Retrains after the first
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

No model with a holdout R² below `MATCHING_MIN_HOLDOUT_R2` (default 0.2) is
activated, not even a profile's first one: an R² near 0 means the model gives
every job about the same score, and the LLM scores better. The first-train trigger
tries again once at least `MATCHING_DRIFT_MIN_LABELS` (default 25) labels are new or
changed since the rejected attempt; feedback on an already scored job counts.

A candidate also never silently replaces a better incumbent. When the profile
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
  outage must not poison the scoring queue. The worker gives MLflow two retries
  (`MLFLOW_HTTP_REQUEST_MAX_RETRIES` in `docker-compose.yml`), about 6 seconds.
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
(`packages/matching/src/opencareerbazaar_matching/features.py`): `name`,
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
| `MATCHING_MIN_HOLDOUT_R2` | `0.2` | Holdout R² below which no model is activated. |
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
`infra/postgres/init/02-mlflow.sh`. The bucket is created by the worker right
before it logs a training run; `S3_BUCKET_MODELS` must name the same bucket as
`MLFLOW_ARTIFACT_ROOT`.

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
`MLFLOW_S3_ENDPOINT_URL` mapping is wrong or the bucket is missing. On a new
installation the bucket does not exist until the first training run, so create it
in the MinIO console before running this smoke test.

## Loop hardening (M30)

Once a model takes over scoring it stops producing training labels, and the
world it was trained on keeps moving. M30 keeps the loop alive and honest: it
records what the model predicted at each label's time so **drift** becomes
measurable, retrains when enough fresh labels disagree with the live model, runs
a small **daily LLM trickle** to keep labels growing, exposes a single admin view
for loop health, and pins down the failure-mode contracts (covered in the
[operational runbook](#operational-runbook)).

### Prediction bookkeeping

Drift is "the label disagrees with what the model thought", so every label needs
to remember what the model thought. Two `match_scores` columns and a bookkeeping
table (migration `0019_matching_drift`) carry that state:

- **`model_predicted`** (`NUMERIC(4,3)`, NULL) — the active model's own
  prediction for the pair at the moment a *label* is written. The LLM scoring
  path and the trickle set it to the row's prior model score **before**
  overwriting (a free drift datapoint); it is NULL when no model has scored the
  pair yet. A model-path write resets it to NULL, because the row now *is* the
  model's prediction.
- **`label_updated_at`** (`TIMESTAMPTZ`, NULL) — stamped whenever an LLM or
  feedback **label** is written (not on model-path writes, which are predictions,
  not labels). Drift only counts labels newer than the last train attempt, so
  this is the freshness clock.
- **`match_trickle_state`** (`profile_id` PK, `last_run_at`) — per-profile daily
  trickle bookkeeping (see [the trickle](#daily-llm-trickle)).

Both write paths that produce a label — `_apply_score` in the scoring worker and
`MatchFeedbackService` — populate the fields.

### Drift-triggered retraining

Retrains after the first model are **drift-driven**, decided by
[`MatchMaintenanceService`](../apps/api/app/services/matching/maintenance_service.py)
and enqueued by the hourly maintenance beat (below). A profile has *drifted* when
enough fresh labels disagree with the model that produced (or should have
produced) them:

- **Baseline (anti-hot-loop).** Only labels newer than the profile's **last train
  attempt** count. The baseline is
  `GREATEST(active.trained_at, MAX(trained_at) over REJECTED candidates)` —
  computed in Python from two scalar queries to stay dialect-agnostic. A rejected
  retrain consumes its labels exactly like an accepted one, so a divergent batch
  the quality gate already turned down **cannot re-trigger** the same retrain
  forever. A rejected candidate that never trained (label-floor rejection) has
  `trained_at IS NULL` and is ignored, so it cannot poison the baseline. With no
  prior attempt the baseline is `None` and every label counts.
- **Divergence count.** `match_scores` rows with `source IN (llm, feedback)`, a
  recorded `model_predicted`, `label_updated_at` past the baseline, and
  `abs(score - model_predicted) > MATCHING_DRIFT_DELTA` (default 0.15). At
  `>= MATCHING_DRIFT_MIN_LABELS` (default 25) such rows the profile has drifted.

A drifted profile gets a `train_match_model` task — the **same** M29 task, so the
[quality gate](#quality-gate) still decides whether the retrain is actually
accepted; drift only decides *when to try*. Profiles with a `CANDIDATE` inside
the 1 h guard window are skipped (a train is already in flight).

### Consolidated maintenance beat

A single hourly beat task, `matching_maintenance`
(`MATCHING_MAINTENANCE_INTERVAL_SECONDS`, default 3600 s, queue `matching`), runs
both slow-loop jobs: it enqueues `train_match_model` for every drifted profile,
then dispatches the daily trickle. The 5-minute `dispatch_match_scoring` tick is
unchanged — it still owns steady-state scoring dispatch and the first-train
trigger; only drift retrains and the trickle live on the hourly beat.

### Daily LLM trickle

Because a live model no longer emits labels, the trickle re-injects a trickle of
LLM labels so the next drift check and retrain have fresh signal. Per finalized,
active-model profile, at most once every
[`TRICKLE_WINDOW`](../apps/api/app/services/matching/maintenance_service.py) (24 h):

1. Select up to `MATCHING_TRICKLE_DAILY_BUDGET` (default 10) `match_scores` rows
   with `source=model` and `feedback IS NULL`, ordered **least-confident first**
   (`abs(score - 0.5)` ascending; `scored_at` descending breaks ties).
2. Stamp `match_trickle_state.last_run_at` for every due profile and commit
   **before** publishing any task (persist-then-publish); a lost enqueue is
   re-picked tomorrow. A profile with zero eligible rows is still stamped, so it
   is not re-scanned every tick.
3. Enqueue `rescore_match_llm(score_id)` for each selected row.

`rescore_match_llm` skips the row if feedback appeared meanwhile or it is no
longer a model row, preserves the prior model score into `model_predicted`, runs
the LLM scorer, and rewrites the row with `source=llm` and a fresh
`label_updated_at`. There is **no outbox row** for a trickle rescore: a lost or
transiently-failed rescore is simply re-picked by tomorrow's trickle, so
permanent conditions return cleanly and only transient errors re-raise for Celery
autoretry.

> **Future work — novelty prioritization.** The trickle picks the model's
> *least-confident* rows (`abs(score - 0.5)` smallest). It does **not** yet prefer
> *unusual* jobs — a cluster whose features are far from the profile's training
> distribution is where a model is most likely wrong, but v1 has no novelty
> signal. A later iteration can rank trickle candidates by distance from the
> training set (or model prediction variance) instead of, or alongside,
> confidence. Tracked as a spec §3 non-goal.

### Admin observability

`GET /api/v1/admin/matching/overview` (behind `require_admin`; a non-admin caller
gets **403**) answers "is the matching loop healthy?" in one call. For every
finalized, non-deleted profile it returns one row
([`MatchAdminOverviewService`](../apps/api/app/services/matching/admin_overview_service.py)):

| Field | Meaning |
|---|---|
| `label_counts` | `match_scores` counts by source (`llm` / `model` / `feedback`). |
| `outbox_depth` | Open `match_scoring_jobs` counts: `queued`, `in_progress`, `failed`. |
| `active_model` | The active model's `extractor`, `holdout_mae`, `holdout_r2`, `trained_at`, `label_count` (or `null` when none is active). |
| `pending_drift_count` | Fresh divergent labels against the active model (the same count the drift check compares to `MATCHING_DRIFT_MIN_LABELS`, echoed as `drift_min_labels` at the top level). |
| `last_trickle_run_at` | `match_trickle_state.last_run_at`, or `null` if the trickle never ran. |

The web admin surface (`apps/web/src/app/admin/matching/page.tsx`) renders these
rows per profile.

## End-to-end lifecycle

The whole loop, from a finished profile to a self-maintaining model, in the order
events actually happen:

```
finalize ─► save filter ─► backfill ─► LLM labels ─► first train ─► model takeover
                              ▲                          (≥ 100)          │
                              │                                           ▼
                       dispatch tick ◄── new enhanced clusters      feedback / drift
                                                                          │
                                                        ┌─────────────────┤
                                                        ▼                 ▼
                                                  daily trickle     drift retrain
                                                  (LLM re-labels)   (quality gate)
```

1. **Finalize** — `POST /api/v1/profiles/{id}/finalize` freezes a `ready` profile
   into the immutable `finalized` state
   ([lifecycle](#profile-lifecycle-and-finalization-gating)). Matching is gated on
   this state, so a score always refers to a fixed profile snapshot.
2. **Save the filter** — `PUT …/match-filter` stores one validated `ClusterFilters`
   document. On a **finalized** profile this triggers **backfill**: the newest
   matching, unscored clusters are enqueued to `match_scoring_jobs`, capped at
   `MATCHING_PROFILE_SCORING_CAP` (500). New enhanced clusters keep arriving via
   the 5-minute [dispatch tick](#architecture-backfill-dispatch-and-the-outbox),
   uncapped.
3. **LLM bootstrap** — with no active model, `score_match` scores each pair with
   the [LLM judge](#scoring-pipeline-m27): a redacted profile plus the job text
   yield six subscores and a deterministic overall, written `source=llm`.
4. **First train** — once a profile has `>= MATCHING_MIN_TRAINING_LABELS` (100)
   `match_scores` rows (with no active model and no in-flight candidate), the
   dispatch tick's [first-train trigger](#first-train-trigger) enqueues
   `train_match_model`.
5. **Quality gate** — training fits a per-profile ridge model, logs it to MLflow,
   and only activates the candidate if its holdout R² reaches
   `MATCHING_MIN_HOLDOUT_R2` and (when an incumbent exists) its holdout MAE
   is no worse than the incumbent's plus `MATCHING_RETRAIN_MAE_TOLERANCE`. The
   first ever model has no incumbent and only has to pass the R² minimum.
6. **Model takeover** — with an active model, `score_match` scores with the
   [`MatchPredictor`](#model-takeover-in-score_match) instead of the LLM
   (`source=model`, fit-feature subscores). Feedback rows are never overwritten,
   on either path.
7. **Feedback** — 👍 / 👎 / dismiss overwrite the score to a `feedback` label and
   record `model_predicted` / `label_updated_at`; these labels outweigh bootstrap
   labels in the next fit ([feedback semantics](#feedback-semantics)).
8. **Drift + trickle** — the hourly [maintenance beat](#consolidated-maintenance-beat)
   retrains a profile whose fresh labels have [drifted](#drift-triggered-retraining)
   from its model, and the [daily trickle](#daily-llm-trickle) re-judges the
   model's least-confident scores with the LLM so labels keep growing. Each
   retrain runs back through the same quality gate at step 5.

## Configuration reference

Every matching variable, its default (from
[`config.py`](../apps/api/app/core/config.py)), and the milestone that introduced
it. This table mirrors spec §12; all values are present in `.env-example`.

| Env var | Default | Milestone | Purpose |
|---|---|---|---|
| `MATCHING_LLM_MODEL` | `""` (→ `DEFAULT_CHAT_MODEL`, i.e. `free-llm-pool`) | M27 | LLM alias for scoring |
| `MATCHING_WEIGHT_SKILLS` | `0.30` | M27 | Overall-score weight |
| `MATCHING_WEIGHT_EXPERIENCE` | `0.20` | M27 | Overall-score weight |
| `MATCHING_WEIGHT_LANGUAGES` | `0.15` | M27 | Overall-score weight |
| `MATCHING_WEIGHT_LOCATION_REMOTE` | `0.15` | M27 | Overall-score weight |
| `MATCHING_WEIGHT_EDUCATION` | `0.10` | M27 | Overall-score weight |
| `MATCHING_WEIGHT_SALARY_FIT` | `0.10` | M27 | Overall-score weight |
| `MATCHING_JOB_DESCRIPTION_MAX_CHARS` | `8000` | M27 | Prompt truncation |
| `MATCHING_PROFILE_SCORING_CAP` | `500` | M27 | Backfill burst cap per filter save |
| `MATCHING_DISPATCH_INTERVAL_SECONDS` | `300` | M27 | Continuous dispatch tick |
| `LOG_MATCHING_LEVEL` | `INFO` | M27 | Matching component log level |
| `MATCHING_DISPLAY_THRESHOLD` | `0.60` | M28 | Matches-page cutoff |
| `MATCHING_MIN_TRAINING_LABELS` | `100` | M29 | First-train trigger |
| `MATCHING_FEEDBACK_SAMPLE_WEIGHT` | `5.0` | M29 | Feedback label weight in training |
| `MATCHING_RETRAIN_MAE_TOLERANCE` | `0.0` | M29 | Quality-gate slack |
| `MATCHING_MIN_HOLDOUT_R2` | `0.2` | M31 | Minimum quality of any active model |
| `MATCHING_MODEL_CACHE_SIZE` | `8` | M29 | Per-process predictor LRU size |
| `MLFLOW_POSTGRES_USER` / `_PASSWORD` / `_DB` | `mlflow` / `mlflow` / `mlflow` | M29 | MLflow tracking DB (init script) |
| `MATCHING_DRIFT_DELTA` | `0.15` | M30 | Label-vs-prediction divergence threshold |
| `MATCHING_DRIFT_MIN_LABELS` | `25` | M30 | Labels needed to retrain: divergent ones, or new ones after a rejected first model |
| `MATCHING_MAINTENANCE_INTERVAL_SECONDS` | `3600` | M30 | Maintenance beat (drift + trickle) |
| `MATCHING_TRICKLE_DAILY_BUDGET` | `10` | M30 | LLM re-labels per profile per day |

Reused, not matching-specific: `MLFLOW_TRACKING_URI`, `MLFLOW_ARTIFACT_ROOT`,
`OUTBOX_*`, `DEFAULT_CHAT_MODEL`, `LITELLM_*`, `S3_*`. The `MLFLOW_POSTGRES_*`
defaults shown are the `.env-example` / compose values (spec §12 lists them as
deployment-supplied); the worker also needs `MLFLOW_S3_ENDPOINT_URL` and `AWS_*`
mapped from `S3_*` for MinIO artifact download (see
[Training and inference](#environment-reference-m29)).

## Operational runbook

Diagnosis and recovery for the four ways the loop degrades. All SQL examples run
against the app database; from a compose deployment:

```bash
docker compose exec postgres psql -U "${POSTGRES_USER}" -d "${POSTGRES_DB}"
```

Matching services and workers log to `<LOG_DIR>/matching/general/<date>.log`
(component `matching`); the outbox drain logs under
`<LOG_DIR>/api/general/<date>.log` (it runs as the `api` component).

### 1. Stalled matching outbox

**Symptom.** Scored counts stop rising; `/matches/stats` shows a growing
`pending` (or non-zero `failed`); the admin overview's `outbox_depth` climbs.

**Diagnose.**

- Admin view: `GET /api/v1/admin/matching/overview` → per-profile `outbox_depth`
  (`queued` / `in_progress` / `failed`). User-facing equivalent for one profile:
  `GET …/matches/stats` (`pending` = queued + in_progress, `failed`).
- Inspect the outbox directly:

  ```sql
  SELECT status, count(*), max(attempts) AS max_attempts
  FROM match_scoring_jobs
  GROUP BY status;

  -- the actual failures, with their last error:
  SELECT id, profile_id, cluster_id, attempts, last_error, started_at
  FROM match_scoring_jobs
  WHERE status = 'failed'
  ORDER BY attempts DESC
  LIMIT 20;
  ```

- Grep the matching log for `match scoring failed` /
  `match scoring permanently failed`.

**How the drain behaves.** The beat task `drain_stalled_outboxes`
(`OUTBOX_DRAIN_INTERVAL_SECONDS`, default 60 s) redrives `match_scoring_jobs`
rows whose last activity is older than `OUTBOX_STALE_AFTER_SECONDS` (300 s) and
whose status is `queued` / `in_progress`, **plus** `failed` rows still under
`OUTBOX_DRAIN_MAX_ATTEMPTS` (5). A row stuck `in_progress` (dead worker) or a lost
enqueue therefore self-heals within a couple of minutes. A **poison message** — a
row that fails deterministically — stops being redriven once its `attempts`
reaches the cap; it then sits `failed` with `attempts >= 5` and its
`last_error` explains why. That is the terminal state, not a bug: fix the root
cause (or delete the row), don't raise the cap.

**Common causes.** No worker consuming the `matching` queue (the default compose
worker lists `matching` in `--queues`; a custom worker command must too — see
[Operations](#operations-the-matching-celery-queue)); the LLM gateway down (rows
autoretry then redrive transiently — recover the gateway); a genuinely
unscoreable pair (permanent — `MatchScoringParseError` /
`NoScorableDimensionsError`, capped as above).

### 2. Failed-train triage

**Symptom.** A profile never gets an active model, or a retrain didn't take. Its
newest `match_models` row is `REJECTED`.

`REJECTED` is one status with three distinct causes — tell them apart from the
row's columns and the log:

| Cause | Row fingerprint | Log line |
|---|---|---|
| **Label floor** (`< MATCHING_MIN_TRAINING_LABELS`) | `trained_at IS NULL`, `mlflow_run_id IS NULL`, `label_count < 100` | `match model training rejected: not enough labels` |
| **Trainer / registry exception** | `trained_at IS NULL`, `mlflow_run_id IS NULL` (train or MLflow log threw) | `match model training failed, candidate rejected` (+ `error_type`) |
| **Below the minimum quality** | `trained_at` set, `holdout_r2 < MATCHING_MIN_HOLDOUT_R2` | `match model candidate below minimum quality` (+ `holdout_r2`, `required`) |
| **Lost the quality gate** | `trained_at` set, `mlflow_run_id` / `holdout_mae` set | `match model candidate lost quality gate` (+ `candidate_mae`, `incumbent_mae`) |

**Diagnose.**

```sql
SELECT id, status, label_count, feedback_label_count,
       holdout_mae, holdout_r2, mlflow_run_id, trained_at, created_at
FROM match_models
WHERE profile_id = '<uuid>'
ORDER BY created_at DESC;
```

A rejected candidate **keeps** its `mlflow_run_id` and holdout metrics, so a lost
gate is still an inspectable MLflow run — open it in the MLflow UI
(<http://localhost:5000>) for params (extractor, alpha, label counts) and metrics
(MAE / R²). A label-floor or exception rejection has no run to inspect; check the
matching log with the candidate's `model_id`.

**Note on stuck retrains.** A crashed run leaves a `CANDIDATE` row that blocks new
trains for the 1 h guard window (`CANDIDATE_GUARD_WINDOW`); it ages out on its
own. If you must retrain sooner, delete the stale candidate:
`DELETE FROM match_models WHERE profile_id = '<uuid>' AND status = 'candidate';`.

### 3. MLflow (or MinIO) outage

The registry going down must never wedge scoring or corrupt the model set. Two
directions, deliberately opposite:

- **Scoring degrades to the LLM path.** If the active model's predictor cannot be
  loaded (MLflow or MinIO unreachable), `score_match` logs a **warn**
  (`match model load failed, falling back to LLM scoring`) and scores that pair
  with the LLM instead. The outbox row **completes normally** — an outage is not a
  scoring failure and does not increment `attempts` or poison the queue. Rows
  written during the outage are `source=llm`; the model path resumes
  automatically once the registry is back (the next load succeeds and the cache
  refills).
- **Training fails safe.** During the [quality gate](#quality-gate), loading the
  incumbent is deliberately **not** swallowed: if it throws, the candidate is
  `REJECTED` and the incumbent stays `ACTIVE`. An outage must never activate an
  ungated model. A first-ever train (no incumbent) that can't reach MLflow to log
  its run simply rejects its candidate; the first-train trigger re-enqueues it on
  a later tick once the registry recovers.

**Diagnose.** Grep the matching log for `match model load failed`; confirm
`by_source` in `/matches/stats` shifting back toward `llm` during the outage.
Bring MLflow and MinIO back, verify with the
[smoke test](#mlflow-tracking-backend-m29-t1); no manual score fix-up is needed.

### 4. Re-bootstrapping a profile

To throw away a profile's scores and rebuild them from scratch, delete the score
and outbox rows and re-save the filter. Because `match_scoring_jobs` is
`UNIQUE (profile_id, cluster_id)` and backfill inserts `ON CONFLICT DO NOTHING`, a
leftover **completed** outbox row would silently block re-enqueue — so the outbox
rows must go too. And while any `ACTIVE` model exists, new scores come from the
**model**, not the LLM; delete the models to bootstrap fresh from LLM labels.

```sql
-- re-bootstrap profile '<uuid>' from LLM labels:
DELETE FROM match_scores        WHERE profile_id = '<uuid>';
DELETE FROM match_scoring_jobs  WHERE profile_id = '<uuid>';
DELETE FROM match_models        WHERE profile_id = '<uuid>';  -- else the model re-scores
DELETE FROM match_trickle_state WHERE profile_id = '<uuid>';  -- reset the daily trickle
```

Then re-save the filter to trigger backfill:

```
PUT /api/v1/profiles/<uuid>/match-filter   (the same filter body)
```

Backfill re-enqueues the newest matching clusters (capped at
`MATCHING_PROFILE_SCORING_CAP`); with the models gone, `score_match` uses the LLM
path again, and once the profile re-accumulates `MATCHING_MIN_TRAINING_LABELS`
labels the first-train trigger fires a fresh model.

- **Keep the model, just re-score in place?** Delete only `match_scores` and
  `match_scoring_jobs` (leave `match_models`); the re-saved-filter backfill then
  re-scores via the active model. `match_scores.model_version_id` is
  `ON DELETE SET NULL`, so deleting a model never deletes its scores — order the
  deletes as above (scores first) or clear `model_version_id` yourself.
- **Narrowing then re-widening the filter does not re-score** (decision #2):
  scores are keyed `(profile_id, cluster_id)` independently of the filter. Only
  deleting the score rows forces a re-score.
