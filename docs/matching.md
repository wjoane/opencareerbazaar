# Job matching

**Status:** In progress — M26 shipped (profile finalization + persisted match filter)
and M27 shipped (LLM scoring pipeline). M28–M30 are planned.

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
| M28 | `/matches` page, match read API, feedback capture | Planned |
| M29 | MLflow activation, feature extraction, per-profile ridge training, model inference takeover | Planned |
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

## Matches page and feedback — planned (M28)

The `/matches` page, the match read API, and feedback capture (👍 / 👎 / dismiss,
with clear/restore semantics and the display threshold) land in **M28**. See
spec §8.

## Training and inference — planned (M29)

Per-profile model training (MLflow registry, the `FeatureExtractor` seam and the
`tfidf_structured_v1` extractor, ridge training with a quality gate, and model
takeover of scoring) lands in **M29**. The MLflow runbook (init-script caveat,
smoke test) will live here. See spec §9.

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
`.env-example`. Remaining variables (the `MLFLOW_POSTGRES_*` group) arrive with
the milestones that add them; the full table is in spec §12.
