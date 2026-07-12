# Job matching

**Status:** In progress — M26 shipped (profile finalization + persisted match filter).
M27–M30 are planned.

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
| M27 | LLM scoring pipeline: outbox + `matching` Celery queue, prompt, worker, backfill + continuous dispatch | Planned |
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
that trigger is part of the scoring pipeline (planned, M27).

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

Scoring, backfill on filter save, and the matches view are **planned (M27/M28)**;
the filter model and its endpoints ship in M26.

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
non-goals) and lands with scoring (planned, M27).

## Privacy and data egress

Matching sends profile and job data to an LLM. Two guarantees apply from the
scoring milestone onward, and both are surfaced to the user in the finalize
dialog:

- **Redaction.** Contact fields — name, email, phone, and links — are stripped
  from the profile before it is sent to any LLM provider. `contact.location` is
  kept (it is a matching signal).
- **External egress.** The default model alias `free-llm-pool` routes through
  LiteLLM to **external providers** (OpenRouter / Gemini). Finalizing a profile
  therefore means a **redacted** copy of it may be sent to an external LLM. Set
  `DEFAULT_CHAT_MODEL` (and, later, `MATCHING_LLM_MODEL`) to a local model such as
  `ollama/qwen3:4b` for fully local serving.

The redaction guarantee is enforced in code as part of the scoring worker
(planned, M27); the disclosure copy is present in the finalize UI as of M26.

## Scoring — planned (M27)

The LLM scoring pipeline (outbox table + `matching` Celery queue, the
`matching/score_fit` prompt, per-dimension subscores, and the deterministic
overall-score computation with configurable weights) lands in **M27**. This
section — the six dimensions, default weights, the null-drop/renormalization
rule, and the outbox/queue operations — will be filled in then. See spec §7.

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

M26 introduces **no new environment variables**. The matching configuration
reference (all `MATCHING_*` and `MLFLOW_POSTGRES_*` variables) arrives with the
milestones that add them; the full table is in spec §12.
