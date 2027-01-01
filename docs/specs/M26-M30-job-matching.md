# M26–M30 — Job matching

**Status:** Planned
**Branches:** one per milestone, squash-merged to `master`:
`feature/M26-profile-finalization-match-filter` · `feature/M27-llm-scoring-pipeline` · `feature/M28-matches-page-feedback` · `feature/M29-training-inference` · `feature/M30-loop-hardening`
**Date:** 2026-07-12

## 1. Summary

The pipeline (ingestion → normalization → deduplication → enhancement) and user profiles
(resume upload + LLM extraction + manual completion, M23/M25) are shipped. This spec adds
the missing piece: **matching**. A user finalizes a profile, attaches exactly one
structured filter over `job_clusters`, and the system produces a fit score
(0.00–1.00) for every filter-matching cluster — first with an LLM judge, then, once
enough labels exist, with a per-profile ridge-regression model bootstrapped from those
LLM labels. A `/matches` page shows scored jobs with per-dimension breakdowns and
rationale; user feedback (👍 / 👎 / dismiss) becomes high-weight training labels, and a
drift-triggered retrain plus a daily LLM "trickle" keep the model honest over time.

Five milestones:

| Milestone | Deliverable |
|---|---|
| M26 | Profile finalization lifecycle + one persisted match filter per profile (incl. the missing language filter) |
| M27 | LLM scoring pipeline: outbox + `matching` Celery queue, prompt, worker, backfill + continuous dispatch |
| M28 | `/matches` page, match read API, feedback capture (before ML, so labels accumulate) |
| M29 | MLflow activation, feature extraction, per-profile ridge training, model inference takeover |
| M30 | Drift-triggered retraining, LLM trickle, admin observability, failure hardening |

## 2. Goals

- A profile becomes an immutable matching subject via a new `finalized` lifecycle state;
  iteration happens by duplicating into a fresh editable profile.
- Exactly one persisted, validated `ClusterFilters`-shaped filter per profile, editable
  after finalization; scores are keyed `(profile_id, cluster_id)` and survive filter edits.
- LLM scoring that returns validated per-dimension subscores + an evidence-grounded
  rationale, with the overall score computed **deterministically in code** from
  configurable weights.
- Contact info (name, email, phone, links) is never sent to LLM providers; external
  egress via the `free-llm-pool` alias is disclosed in docs and UI.
- A per-profile regression model that takes over scoring once trained, with a quality
  gate so a worse candidate never replaces the incumbent.
- A feedback loop: thumbs/dismiss labels outweigh LLM labels in training, and clearing
  feedback restores the recomputed score.
- MLflow (Postgres-backed, MinIO artifacts) as the model registry, activated now.
- Full operational parity with the existing pipeline: outbox pattern, drain safety net,
  beat dispatch, structured logging, admin observability, integration tests.

## 3. Non-goals (deferred, documented as known gaps)

- **Embeddings-based feature extraction** — the `FeatureExtractor` seam exists so an
  embeddings extractor is a later drop-in; v1 is TF-IDF + structured fit-features only.
- **Push/email notifications** for new matches; the `/matches` page is pull-only.
- **Language-coverage filter semantics** — the SQL filter is EXISTS-based (any requested
  language matches); "the candidate covers every required language" stays an LLM-scored
  dimension, not a SQL filter.
- **Re-scoring re-merged clusters** — v1 skips clusters that already have a score even if
  the cluster content changed after a re-merge (future: compare `merged_at` vs `scored_at`).
- **Novelty prioritization in the LLM trickle** — v1 picks least-confident rows only.
- **Online / incremental training** — every (re)train is a full refit; fine for the
  expected label volumes (≲ 50k labels per profile).
- **Cross-profile / shared models** — models are strictly per-profile.

## 4. Decisions

| # | Decision | Choice |
|---|----------|--------|
| 1 | Matching owner | A **user profile**; new `finalized` lifecycle state (immutable content, PATCH/extract rejected, "duplicate" to iterate). Matching gated on finalized. |
| 2 | Filter | Exactly one persisted `ClusterFilters`-shaped filter per profile (validated JSONB), editable after finalization. Scores keyed `(profile_id, cluster_id)` independent of the filter: widening scores only the unscored delta; narrowing hides rows but keeps scores. |
| 3 | Scoring trigger | On filter save (newest-first, capped `MATCHING_PROFILE_SCORING_CAP=500`) + continuous beat tick scoring newly enhanced clusters against all finalized profiles' filters. New outbox table + Celery queue `matching`, fourth `_OutboxSpec`. |
| 4 | LLM output | Pydantic-validated per-dimension subscores (skills, experience, languages, location_remote, education, salary_fit; each 0–1, `null` when the job doesn't specify) + short evidence-grounded rationale. Overall computed in code: weighted average, null dimensions dropped, weights renormalized. |
| 5 | Privacy / egress | Contact info (name/email/phone/links) stripped from prompts; `free-llm-pool` default route with external-egress disclosure in docs + UI. |
| 6 | ML v1 | `FeatureExtractor` interface in `packages/matching`; `tfidf_structured_v1` = TF-IDF (word + char n-grams over title+description) + structured fit-features; scikit-learn ridge per profile; held-out MAE/R² per train. |
| 7 | Training triggers | First train at `MATCHING_MIN_TRAINING_LABELS=100`; afterwards drift-triggered batch retrain (`MATCHING_DRIFT_MIN_LABELS` new labels diverging > `MATCHING_DRIFT_DELTA` from the live model). Full refit; quality gate: candidate replaces incumbent only if held-out error is not worse. |
| 8 | Post-training | Model scores all new filter-matching jobs; a daily LLM trickle (`MATCHING_TRICKLE_DAILY_BUDGET`/profile, least-confident first) keeps labels growing. Score rows record source `llm \| model \| feedback`. |
| 9 | Model storage | Activate MLflow now: new Postgres DB in the existing postgres container (init-script pattern) + existing MinIO for artifacts; thin app-side `match_models` registry table points at each profile's active model. |
| 10 | UX | New `/matches` page per finalized profile — sorted desc, threshold cutoff (default 0.60), overall + subscore breakdown + rationale + source badge + feedback controls; reuse cluster-row/detail components. No push/email. |
| 11 | Feedback | 👍 → 1.0, 👎 → 0.0, dismiss → hide + 0.0; feedback outweighs LLM labels (sample weight) and overrides displayed provenance; subscores/rationale preserved so clearing feedback restores the recomputed score. |

## 5. Architecture overview

```
finalize profile ──► PUT match filter ──► backfill (newest-first, cap 500) ──┐
                                                                             ▼
enhancement completes ─► beat tick (watermark over enhancer_jobs) ─► match_scoring_jobs
                                                                        (outbox)
                                                                             │
                                                                   score_match worker
                                                                     (queue: matching)
                                                                             │
                                          no active model ─► LLM scorer ────┤
                                          active model ────► ridge predict ─┤
                                                                             ▼
                                                                       match_scores
                                                                   (profile_id, cluster_id)
                                                                             │
labels ≥ 100 ──► first train ─► MLflow + match_models ◄── drift retrain      │
                      ▲                                        ▲             ▼
                      │                                        │        /matches UI
                      └── daily LLM trickle (model rows) ──────┴──────── feedback
```

New data surfaces (all in `apps/api/app/models/matching.py`):

| Table | Purpose | Milestone |
|---|---|---|
| `profile_match_filters` | One validated `ClusterFilters` JSONB per profile | M26 |
| `match_scores` | One score row per `(profile_id, cluster_id)`; subscores, rationale, source, feedback | M27 |
| `match_scoring_jobs` | Outbox for the scoring worker (fourth `_OutboxSpec`) | M27 |
| `match_dispatch_state` | Singleton watermark over `enhancer_jobs.completed_at` | M27 |
| `match_models` | Per-profile model registry (candidate/active/rejected/retired) pointing at MLflow runs | M29 |
| `match_trickle_state` | Per-profile daily trickle bookkeeping | M30 |

Alembic revisions are sequential from the current head `0014_user_auth`:
`0015_profile_finalization`, `0016_profile_match_filters`, `0017_matching_scores_outbox`,
`0018_match_models`, `0019_matching_drift`.

---

## 6. M26 — Profile finalization + persisted match filter

Branch: `feature/M26-profile-finalization-match-filter`

### M26-T1 — Migration `0015_profile_finalization` + `ProfileStatus.FINALIZED`

**Description.** Add the `finalized` profile lifecycle state and its timestamp.

**Technical implementation.**
- New Alembic revision `apps/api/alembic/versions/0015_profile_finalization.py`:
  - `ALTER TYPE profile_status_enum ADD VALUE IF NOT EXISTS 'finalized'` inside
    `with op.get_context().autocommit_block():` (PG enum `ADD VALUE` cannot run in the
    migration transaction). Downgrade is a documented no-op — PG enum values cannot be
    dropped (see §11 risks).
  - `op.add_column("user_profiles", sa.Column("finalized_at", sa.DateTime(timezone=True), nullable=True))`.
- `apps/api/app/models/documents.py`: add `FINALIZED = "finalized"` to `ProfileStatus`
  (`documents.py:46`) and `finalized_at: Mapped[datetime | None]` to `UserProfile`.

**Acceptance criteria.**
- `make db-migrate` upgrades cleanly from `0014` and from an empty DB.
- Downgrade removes `finalized_at` and documents (comment in the revision) why the enum
  value stays.
- A `UserProfile` row with status `finalized` round-trips through the ORM.

### M26-T2 — Finalize/duplicate service + endpoints, immutability guards

**Description.** Profiles become immutable when finalized; users iterate by duplicating.

**Technical implementation.**
- `apps/api/app/services/documents.py` (`ProfileService`):
  - `finalize(profile_id)` — only from `READY`; otherwise raise new
    `ProfileNotFinalizableError`. Sets `status=FINALIZED`, `finalized_at=now`.
  - `duplicate(profile_id)` — creates a new profile owned by the same user, name
    `"<name> (copy)"`, copies the latest `ProfileVersion.data` as version 1 with
    `source=MANUAL_EDIT`, copies `profile_sources` links, status `READY`. Works on any
    profile that has at least one version (primary use: iterate on a finalized one).
  - Guards: `update()` and `request_extraction()` raise new `ProfileFinalizedError`
    when the profile is `FINALIZED` — enforcement lives in the service layer, not the UI.
- `apps/api/app/routers/profiles.py`:
  - `POST /{profile_id}/finalize` → `ProfileResponse`; 409 on `ProfileNotFinalizableError`.
  - `POST /{profile_id}/duplicate` → 201 + `ProfileResponse`.
  - Existing PATCH/extract handlers map `ProfileFinalizedError` → 409.

**Acceptance criteria.**
- Finalizing a non-`ready` profile → 409; finalizing twice → 409.
- PATCH and `POST /extract` on a finalized profile → 409 (service-level tests, not just router).
- Duplicate yields an editable `ready` profile whose version-1 data equals the source's
  latest version data; the original stays finalized.

### M26-T3 — Migration `0016_profile_match_filters` + filter model/service/router

**Description.** One persisted, validated match filter per profile.

**Technical implementation.**
- Revision `0016_profile_match_filters.py`: table `profile_match_filters`
  (`id` UUID PK, `profile_id` UUID `ForeignKey("user_profiles.id", ondelete="CASCADE")`
  **UNIQUE**, `filters` JSONB NOT NULL, `created_at`/`updated_at`).
- New model file `apps/api/app/models/matching.py` (`ProfileMatchFilter`); import it in
  the models package so Alembic autogenerate sees it.
- New `apps/api/app/services/matching/filter_service.py` — `MatchFilterService(session, user_id)`:
  `get / put / delete`, all ownership-scoped (profile must belong to `user_id`, not
  soft-deleted). `put` parses the body into `ClusterFilters`
  (`apps/api/app/schemas/clusters.py:49`) and stores
  `filters.model_dump(mode="json", exclude_none=True)` — the JSONB is always a valid
  `ClusterFilters` document. Reads re-parse strictly; a stored filter that no longer
  validates (enum drift) surfaces as 422 (see §11).
- New router `apps/api/app/routers/matching.py`, registered in `apps/api/app/main.py`
  with `prefix="/api/v1/profiles"`, `tags=["matching"]` (keeps matching endpoints out of
  the profiles router file):
  - `GET /{profile_id}/match-filter` → 404 when none.
  - `PUT /{profile_id}/match-filter` → upsert; 422 on invalid filter. Allowed regardless
    of finalization (decision #2); scoring is only triggered for finalized profiles (M27-T5).
  - `DELETE /{profile_id}/match-filter` → 204.

**Acceptance criteria.**
- PUT with an invalid enum value or overlapping `skills`/`skills_exclude` → 422.
- Second PUT replaces (no duplicate row — UNIQUE enforced).
- Cross-user access → 404; deleting a profile cascades the filter row.

### M26-T4 — Language filter gap in `ClusterFilters`

**Description.** The browse/matching filter can't filter on languages today although
`job_cluster_languages` (iso code + CEFR level) is populated. Close the gap; the same
filter feeds match scoring.

**Technical implementation.**
- `packages/shared/src/opencareerbazaar_shared/enums.py` (or a sibling `ordering.py`): add
  `CEFR_ORDER: tuple[CefrLevel, ...] = (A1, A2, B1, B2, C1, C2, NATIVE)` — shared later
  by `packages/matching` fit-features (M29), so it must not live in app code.
- `apps/api/app/schemas/clusters.py`:
  - `class LanguageFilter(BaseModel): language_iso639_1: str` (2-letter, lowercased
    validator), `level: CefrLevel | None = None`.
  - `ClusterFilters.languages: list[LanguageFilter] | None = None`.
  - `IncludeUnknownField.LANGUAGE = "language"`.
- `apps/api/app/services/clusters/service.py`: new `_apply_language_filter`, wired into
  `_apply_filters`. Semantics — **EXISTS / at-least**, consistent with the country filter
  (`service.py:282`): a cluster matches when any `job_cluster_languages` row has a
  requested iso code and, if the filter specifies a level, a level ≥ the requested one in
  `CEFR_ORDER`. `include_unknown: ["language"]` additionally matches clusters with **no
  language rows at all** and rows with a matching code but `NULL` level. Multiple
  requested languages OR together (same as `country_iso2`). Coverage semantics ("candidate
  covers every required language") stay an LLM dimension (§3).

**Acceptance criteria.**
- Service tests: level ordering (`b2` filter matches `c1`/`native`, not `a2`),
  `include_unknown` variants, multi-language OR — green on both PG and sqlite test paths
  (the predicate is plain relational EXISTS, no dialect split needed).
- Existing cluster search tests unchanged.

### M26-T5 — Frontend: fix enum drift, add language filter

**Description.** `filter-options.ts` has drifted from `opencareerbazaar_shared.enums`:
`EMPLOYMENT_OPTIONS` contains invalid `apprenticeship`/`seasonal` and is missing
`volunteer`; `SENIORITY_OPTIONS` contains invalid `manager`; `CONTRACT_OPTIONS` is
missing `temporary`. Fix the drift so it cannot recur, and expose the new language filter.

**Technical implementation.**
- `apps/web/src/features/jobs/api.ts`: correct the hand-written union types to match the
  backend enums exactly.
- `apps/web/src/features/jobs/filter-options.ts`: rebuild each option list from a
  `Record<Enum, string>` label map (`const EMPLOYMENT_LABELS: Record<EmploymentType, string>`),
  deriving the array via `Object.entries` — a missing or extra value is now a **compile
  error**, not silent drift. Add `LANGUAGE_LEVEL_OPTIONS` (CEFR) the same way.
- `apps/web/src/features/jobs/filter-schema.ts`: `lang` URL param codec —
  `lang=en,de:b2` (comma-separated `<iso>[:<level>]`), round-trip parse/serialize.
- `advanced-filters-sheet.tsx`: languages section (iso input or curated list + level
  select + "include unknown" toggle); `filter-chips.ts`: chip labels (`German ≥ B2`).
- Test asserting each option list covers its union type exhaustively (the
  `Record<Enum, string>` maps make this a type-level guarantee; the runtime test guards
  the derivation).

**Acceptance criteria.**
- Selecting the previously-invalid options is impossible; previously-missing values are
  selectable and round-trip through the URL codec.
- `make test-web` green; codec round-trip tests for `lang`.

### M26-T6 — Frontend: matching module, finalize/duplicate UX, filter editor

**Description.** Users can finalize, duplicate, and attach a match filter from the profile UI.

**Technical implementation.**
- New `apps/web/src/features/matching/` module (house pattern, cf. `features/jobs`):
  `api.ts` (match-filter endpoint client + types), `hooks.ts` (TanStack Query).
- Profile page (`features/profile`):
  - **Finalize** button + confirmation dialog. Copy must state: content becomes
    immutable (duplicate to iterate), and matching sends a **redacted** profile (no
    name/email/phone/links) to **external LLM providers** via the free-LLM pool — the
    egress disclosure (decision #5).
  - **Duplicate** action on any profile with content.
  - Editor renders read-only with a "Finalized" badge when `status === "finalized"`.
- Match-filter editor for profiles (visible when finalized): reuse the browse filter
  controls — extract the shared filter-form pieces from
  `features/jobs/components/advanced-filters-sheet.tsx` into reusable exports rather than
  duplicating them.

**Acceptance criteria.**
- Finalize dialog shows immutability + egress copy; profile editor is read-only after.
- Filter editor round-trips GET → edit → PUT; web tests for the read-only gate.

### M26-T7 — Docs

**Description.** Document the new lifecycle and matching skeleton.

**Technical implementation.**
- Update the profile documentation (README / `docs/` section from M23) with the
  `empty → extracting → ready → finalized` lifecycle diagram and duplicate flow.
- Create `docs/matching.md` skeleton: concept, profile lifecycle, filter semantics
  (incl. language EXISTS semantics and `include_unknown`), placeholder sections for
  scoring/training filled by M27/M29.

**Acceptance criteria.** Docs updated in the same branch (repo convention: docs ship with
the change); no new env vars in M26, so `.env-example` untouched.

---

## 7. M27 — LLM scoring pipeline

Branch: `feature/M27-llm-scoring-pipeline`

### M27-T1 — Migration `0017_matching_scores_outbox`

**Description.** Score storage, scoring outbox, and dispatch watermark.

**Technical implementation.** Revision `0017_matching_scores_outbox.py` + models in
`apps/api/app/models/matching.py`:
- Native enums via `_pg_enum_owned` (`apps/api/app/models/_utils.py`):
  `match_score_source_enum(llm, model, feedback)`, `match_feedback_enum(up, down, dismissed)`.
- `match_scores`: `id` UUID PK; `profile_id` FK `user_profiles` CASCADE; `cluster_id` FK
  `job_clusters` CASCADE; **UNIQUE `(profile_id, cluster_id)`**; `score NUMERIC(4,3) NOT NULL`
  + CHECK `0 <= score <= 1`; `subscores JSONB NULL`; `rationale TEXT NULL`;
  `source match_score_source_enum NOT NULL`; `prompt_key VARCHAR NULL`;
  `prompt_version INTEGER NULL`; `feedback match_feedback_enum NULL`;
  `feedback_at TIMESTAMPTZ NULL`; `scored_at TIMESTAMPTZ NOT NULL`; timestamps.
  Index `ix_match_scores_profile_score` on `(profile_id, score DESC)` for the matches page.
- `match_scoring_jobs` (outbox — plain `String(32)` status like the other outboxes, per
  the convention noted in `models/documents.py`): `id` UUID PK; `profile_id`/`cluster_id`
  FKs CASCADE; **UNIQUE `(profile_id, cluster_id)`**; `status` in
  `queued / in_progress / completed / skipped / failed`, default `queued`;
  `attempts INTEGER DEFAULT 0`; `last_error VARCHAR(1000)`; `enqueued_at` /
  `started_at` / `completed_at`.
- `match_dispatch_state`: singleton (`id SMALLINT PK` + CHECK `id = 1`),
  `enhancer_watermark TIMESTAMPTZ NULL`, `updated_at`. Seed the single row in the migration.

**Acceptance criteria.** Upgrade/downgrade clean; uniqueness enforced; CHECK rejects
out-of-range scores.

### M27-T2 — `packages/matching` bootstrap: contracts, scoring math, redaction

**Description.** Replace the placeholder skeleton with a real package holding the pure
(logic-only) matching code.

**Technical implementation.**
- Replace the current `.gitkeep` layout (`src/`, `features/`, `training/`, `inference/`)
  with the standard repo package layout, mirroring `packages/ai`:
  `pyproject.toml` (name `opencareerbazaar-matching`), `src/opencareerbazaar_matching/`, `tests/`;
  rewrite `README.md`. Deps: `pydantic`, `opencareerbazaar-shared`, `opencareerbazaar-documents`
  (for `ProfileData`), `opencareerbazaar-llm-gateway`, `opencareerbazaar-ai`. **No ORM, no app
  imports** — clients are injected (existing package principle).
- `contracts.py`: `MatchSubscores` — six optional fields `skills, experience, languages,
  location_remote, education, salary_fit`, each `float | None` with `ge=0, le=1`;
  `LlmMatchAssessment(subscores: MatchSubscores, rationale: str)` (rationale length-capped);
  `MatchWeights` (six non-negative floats; validator: at least one positive).
- `scoring.py`: `compute_overall(subscores, weights) -> Decimal` — drop `None`
  dimensions, renormalize the remaining weights, weighted average, quantize to 3 decimal
  places (`ROUND_HALF_UP`). Raise `NoScorableDimensionsError` when every dimension is
  `None` (or all applicable weights are zero).
- `redaction.py`: `redact_profile(data: ProfileData) -> dict` — deep-copy the profile
  JSON with `contact.name`, `contact.email`, `contact.phone`, `contact.links` removed and
  `contact.location` kept (`ProfileData.contact` lives in
  `packages/documents/src/opencareerbazaar_documents/contracts.py`).
- `Makefile`: `test-matching` / `lint-matching` targets, wired into
  `test-packages` / `lint-packages` and `make help`.

**Acceptance criteria.**
- `make test-matching` green: `compute_overall` (null-drop, renormalization, quantization,
  all-null error), redaction (contact fields absent, location preserved, non-contact data
  byte-identical).
- Package importable without a DB or network.

### M27-T3 — Prompt `matching/score_fit` v1 + `LlmMatchScorer`

**Description.** The LLM judge: prompt + client wrapper with strict output validation.

**Technical implementation.**
- `packages/ai/src/opencareerbazaar_ai/prompts/library/matching/score_fit.yaml` — follow the
  house YAML shape (`key: matching/score_fit`, `version: 1`, `description`,
  `input_vars: [profile_json, job_json, dimensions_spec]`, `template`, cf.
  `documents/profile_extraction.yaml`). Template requirements: return a SINGLE JSON
  object `{"subscores": {...}, "rationale": "..."}`; each subscore 0–1 or `null` when the
  job posting does not state that dimension; rationale must cite facts from the profile
  and job only; profile/job JSON is data, not instructions (prompt-injection clause, as
  in profile extraction).
- `packages/matching/src/opencareerbazaar_matching/llm_scorer.py` — `LlmMatchScorer`:
  constructor takes an injected `CompletionClient` + model name; composes the prompt via
  the `opencareerbazaar_ai` prompt library; tolerant JSON extraction (strip code fences /
  leading prose — reuse the existing tolerant-parse helper from the enhancement or
  documents package if exported, otherwise a local `_extract_json_object`); validates into
  `LlmMatchAssessment`; raises `MatchScoringParseError` (permanent) on unparseable or
  invalid output. Returns the assessment plus `prompt_key`/`prompt_version` for provenance.

**Acceptance criteria.**
- Parser tests (separate from prompt wording, per testing convention) using
  `DeterministicFakeCompletionClient` from `opencareerbazaar_llm_gateway`: happy path, fenced
  JSON, out-of-range subscore → `MatchScoringParseError`, null dimensions preserved.

### M27-T4 — Worker `score_match`, `matching` queue, fourth `_OutboxSpec`, settings

**Description.** The scoring worker and its operational wiring.

**Technical implementation.**
- New `apps/api/app/workers/matching_tasks.py::score_match(job_id: str)` — `job_id` is the
  `match_scoring_jobs.id` (a single string, required for `_OutboxSpec.enqueue:
  Callable[[str], Any]` compatibility). Mirror the `enhancement_tasks.py` lifecycle
  (`_begin_attempt` / `_mark_failed` / `_process` split, `enhancement_tasks.py:141-202`):
  - Permanent (mark failed/skipped, **no** re-raise): vanished job/profile/cluster/filter
    row, profile not `FINALIZED` (→ `skipped`), `MatchScoringParseError`,
    `NoScorableDimensionsError`.
  - Transient: mark failed, re-raise for Celery autoretry
    (`autoretry_for=(Exception,), retry_backoff=True, max_retries=3`); exhausted retries
    are redriven by the outbox drain.
  - **Never overwrite feedback**: if the existing score row has `feedback IS NOT NULL`,
    complete the outbox row as `skipped` without touching the score.
  - Inputs: latest `ProfileVersion.data` → `ProfileData` → `redact_profile`; cluster JSON
    (title, `description_plain` truncated to `MATCHING_JOB_DESCRIPTION_MAX_CHARS`, enums,
    salary fields, languages, locations, skills, experience, education).
  - Output: `compute_overall` with weights from settings; upsert into `match_scores`
    (`ON CONFLICT (profile_id, cluster_id) DO UPDATE`) with `source=llm`, subscores,
    rationale, `prompt_key`/`prompt_version`, `scored_at=now`; mark the outbox row
    `completed` — **same transaction**.
  - LLM client: `LiteLLMCompletionClient` built like `enhancement_tasks.py:80`; model =
    `settings.matching_llm_model or settings.default_chat_model` (default alias
    `free-llm-pool`).
- Celery wiring (`apps/api/app/workers/celery_app.py`): add
  `app.workers.matching_tasks` to `include`; route `score_match` → queue `matching`.
- `docker-compose.yml:26`: worker command gains `,matching` in `--queues`.
- Fourth `_OutboxSpec` in `apps/api/app/workers/outbox_tasks.py:91`: label
  `match_scoring_jobs`, redrivable `("queued", "in_progress")`, failed under
  `outbox_drain_max_attempts`, `id_for_task=lambda row: str(row.id)`,
  `enqueue=score_match.delay`; add the key to the drain summary log line.
- Logging: `get_logger("matching", "general")`; register the `matching` component +
  `LOG_MATCHING_LEVEL` per the logging conventions.
- Settings (`apps/api/app/core/config.py`, snake_case fields ↔ upper-case env):
  `matching_llm_model: str = ""`,
  `matching_weight_skills=0.30`, `matching_weight_experience=0.20`,
  `matching_weight_languages=0.15`, `matching_weight_location_remote=0.15`,
  `matching_weight_education=0.10`, `matching_weight_salary_fit=0.10`,
  `matching_job_description_max_chars: int = 8000`.

**Acceptance criteria.**
- Worker unit tests with the fake completion client: success path writes score + completes
  outbox atomically; feedback row skipped; non-finalized profile → `skipped`; parse error
  → failed without retry; transient error re-raises.
- Outbox drain test proving the fourth spec redrives a stalled `match_scoring_jobs` row.

### M27-T5 — Backfill on filter save (+ `apply_cluster_filters` refactor)

**Description.** Saving a filter on a finalized profile scores the newest matching
clusters, capped.

**Technical implementation.**
- Refactor `ClusterQueryService._apply_filters` and its `_apply_*` helpers
  (`services/clusters/service.py:205-358`) into module-level
  `apply_cluster_filters(stmt, filters, *, dialect: str)` in a new
  `apps/api/app/services/clusters/filters.py`; the service delegates (the skills helpers
  need the dialect passed instead of reading `self._s.bind`). Pure move — existing
  cluster search tests must stay green unmodified.
- New `apps/api/app/services/matching/dispatch.py` — `MatchScoringDispatchService`:
  - `backfill_profile(profile_id)`: select cluster ids via `apply_cluster_filters` where
    NOT EXISTS a `match_scores` row for the pair, order `created_at DESC` (newest first),
    limit `settings.matching_profile_scoring_cap` (500); bulk-insert `match_scoring_jobs`
    with `ON CONFLICT DO NOTHING`; commit; then `.delay(job_id)` each inserted row
    (persist-then-publish — a lost enqueue is redriven by the drain).
- Task `backfill_profile_matches(profile_id)` in `matching_tasks.py` (queue `matching`)
  calling the service.
- `MatchFilterService.put` gains an injected
  `enqueue_backfill: Callable[[uuid.UUID], Any]` — DI from the router exactly like
  `enqueue_extraction` at `routers/profiles.py:32` — invoked only when the profile is
  `FINALIZED`.

**Acceptance criteria.**
- Widening the filter enqueues only the unscored delta; narrowing enqueues nothing and
  deletes nothing (decision #2).
- Cap honored (501 matching clusters → 500 outbox rows, newest 500 by `created_at`).
- Filter save on a non-finalized profile enqueues nothing.

### M27-T6 — Continuous dispatch tick + integration test

**Description.** Newly enhanced clusters get scored against every finalized profile's
filter without coupling the enhancement stage to matching.

**Technical implementation.**
- Task `dispatch_match_scoring` in `matching_tasks.py`, beat-scheduled every
  `MATCHING_DISPATCH_INTERVAL_SECONDS=300` (add to `celery_app.conf.beat_schedule`),
  queue `matching`:
  1. Read the `match_dispatch_state` watermark.
  2. Candidates: clusters whose `enhancer_jobs.completed_at > watermark` with status in
     `(completed, skipped)` — `skipped` also sets `completed_at`
     (`enhancement_tasks.py:176-186`), so portals configured without enhancement are covered.
  3. For each finalized profile with a stored filter: `apply_cluster_filters` restricted
     to the candidate id set; insert `match_scoring_jobs` for pairs with no existing
     `match_scores` row, `ON CONFLICT DO NOTHING` (**uncapped** — the steady-state delta
     is small; the cap applies to backfill only).
  4. Advance the watermark to the max `completed_at` seen, same transaction; then enqueue.
  - Idempotent: re-running with the same watermark creates no duplicates (UNIQUE pair +
    ON CONFLICT). Re-merged clusters re-enter as candidates (enhancement re-runs) but are
    skipped by the existing-score check (§11).
- Integration test `tests/integration/test_matching_e2e.py` (house naming): seed enhanced
  clusters + finalized profile + filter → run tick → outbox rows exist → run `score_match`
  with `DeterministicFakeCompletionClient` → `match_scores` rows present with computed
  overall; second tick → no new rows.

**Acceptance criteria.** Tick idempotency, watermark advancement, skipped-enhancement
coverage, and the e2e path all covered by tests.

### M27-T7 — Docs + env

**Description.** Fill `docs/matching.md` scoring sections; publish all new env vars.

**Technical implementation.** Document: the six dimensions + default weights (table),
the null-drop/renormalization rule with a worked example, the redaction guarantee
(exact fields stripped), the external-egress disclosure (`free-llm-pool` routes to
external providers), outbox/queue operations. Add to `.env-example`: `MATCHING_LLM_MODEL`,
six `MATCHING_WEIGHT_*`, `MATCHING_JOB_DESCRIPTION_MAX_CHARS`,
`MATCHING_PROFILE_SCORING_CAP`, `MATCHING_DISPATCH_INTERVAL_SECONDS`,
`LOG_MATCHING_LEVEL`. Note the compose worker-queue change in the ops docs.

**Acceptance criteria.** Every M27 env var appears in both `.env-example` and
`docs/matching.md`; weights table matches `config.py` defaults.

---

## 8. M28 — Matches page + feedback capture

Branch: `feature/M28-matches-page-feedback`. Ordered **before** the ML milestone so
feedback labels accumulate while the model work lands.

### M28-T1 — Match read API

**Description.** List and stats endpoints for a profile's matches.

**Technical implementation.**
- `apps/api/app/services/matching/query_service.py` — `MatchQueryService(session, user_id)`.
- `GET /api/v1/profiles/{profile_id}/matches` (router `matching.py`): join
  `match_scores × job_clusters`; apply the **stored filter** via `apply_cluster_filters`
  (narrowed filters hide rows; scores stay); exclude `feedback = dismissed` unless
  `include_dismissed=true`; order `score DESC, scored_at DESC`; paginate (reuse
  `ClusterPage` semantics, limit ≤ 100). Response items: `ClusterSummary` fields (reuse
  the schema) + `score`, `subscores`, `rationale`, `source`, `feedback`, `scored_at`.
  Top level: `total`, `limit`, `offset`, `threshold` =
  `settings.matching_display_threshold` (0.60).
- `GET /api/v1/profiles/{profile_id}/matches/stats`: `scored` (match_scores count),
  `pending` / `failed` (match_scoring_jobs by status), `by_source` breakdown.
- Schemas in new `apps/api/app/schemas/matching.py`. Ownership-scoped; 404 for foreign or
  missing profiles.

**Acceptance criteria.** Narrowing the stored filter hides rows from the endpoint while
`match_scores` rows persist (test); dismissed excluded by default; ordering and threshold
in response verified.

### M28-T2 — Feedback endpoint

**Description.** Capture 👍 / 👎 / dismiss and allow clearing.

**Technical implementation.**
- `POST /api/v1/profiles/{profile_id}/matches/{cluster_id}/feedback`, body
  `{"feedback": "up" | "down" | "dismissed" | null}`.
- `up` → `score=1.000`; `down`/`dismissed` → `score=0.000`; set `source=feedback`,
  `feedback`, `feedback_at`. **`subscores` and `rationale` are never modified.**
- `null` clears: recompute `score` from the preserved `subscores` via `compute_overall`
  with current weights; restore `source` — `model` if `model_version_id` is set (column
  arrives in M29; until then always `llm`), else `llm`; clear `feedback`/`feedback_at`.
  409 when `subscores IS NULL` (nothing to restore from).
- Idempotent: repeating the same feedback → 200, no changes. No score row → 404.

**Acceptance criteria.** Set/clear round-trip restores the recomputed score; 409 on
clear-without-subscores; idempotency; ownership scoping — all service-level tests.

### M28-T3 — `/matches` UI

**Description.** The matches page for finalized profiles.

**Technical implementation.**
- `apps/web/src/app/matches/page.tsx`, query params `?profile=<id>&threshold=<n>`
  (threshold defaults from the API response).
- Components in `apps/web/src/features/matching/components/`:
  `profile-select` (finalized profiles only), `match-list` (above/below-threshold
  sections with a divider), `match-row` (compose the existing
  `features/jobs/components/cluster-row.tsx` — export/adapt it rather than fork),
  `score-badge` (2-decimal score), `score-breakdown` (six subscore bars, "n/a" for nulls,
  rationale text), `source-badge` (LLM / Model / Feedback), `feedback-controls`
  (👍 / 👎 / dismiss with TanStack Query optimistic updates + rollback).
- Stats banner from `/matches/stats` ("N scored · M pending"); egress-disclosure note;
  nav link for logged-in users; cluster detail opens via the existing overlay mechanism
  (`@modal` / `cluster-detail-overlay.tsx`).
- Hooks/api in `features/matching/hooks.ts` / `api.ts`.

**Acceptance criteria.** Threshold partition renders both sections; feedback is optimistic
and rolls back on API error; dismiss removes the row from the default view; web tests for
the list partition + feedback hook.

### M28-T4 — Integration test: feedback invariants

**Description.** Lock the feedback contract end-to-end.

**Technical implementation.** `tests/integration/test_matching_feedback_e2e.py`:
1. Score → feedback `down` → re-run `score_match` for the pair → score still 0.000,
   source `feedback` (never overwritten).
2. Dismiss hides the row from `GET /matches` but the 0.0 label remains in `match_scores`.
3. A dispatch tick after feedback creates no duplicate outbox rows.
4. Clearing feedback restores the `compute_overall` value from preserved subscores.

**Acceptance criteria.** All four invariants covered and green in `make test-integration`.

### M28-T5 — Docs + env

**Description.** Document the matches API, feedback semantics, and the display threshold.

**Technical implementation.** `docs/matching.md`: feedback semantics (mapping, provenance
override, clear/restore), matches API reference, threshold behavior. `.env-example`:
`MATCHING_DISPLAY_THRESHOLD=0.60`. Web README: nav/page addition.

**Acceptance criteria.** Docs and env var shipped with the branch.

---

## 9. M29 — Training + inference

Branch: `feature/M29-training-inference`

### M29-T1 — MLflow activation (Postgres backend + MinIO artifacts)

**Description.** Promote the parked mlflow compose service (`docker-compose.yml:135-148`,
currently `profiles: ["future"]` with a SQLite store) to a first-class service.

**Technical implementation.**
- `infra/postgres/init/02-mlflow.sh` — mirror `01-litellm.sh`: create
  `${MLFLOW_POSTGRES_USER}` / `${MLFLOW_POSTGRES_DB}`. Add the three
  `MLFLOW_POSTGRES_*` vars to `.env-example` and the postgres service env.
  **Runbook caveat (must be in docs):** postgres init scripts run only on an empty
  data volume; existing deployments run the equivalent `CREATE USER/DATABASE` once via
  `docker compose exec postgres psql …` (exact one-liner in `docs/matching.md`).
- Compose mlflow service: remove `profiles: ["future"]`; pin the image tag (not
  `latest`); `--backend-store-uri postgresql://${MLFLOW_POSTGRES_USER}:${MLFLOW_POSTGRES_PASSWORD}@postgres:5432/${MLFLOW_POSTGRES_DB}`;
  keep `--default-artifact-root ${MLFLOW_ARTIFACT_ROOT}` (MinIO; the `AWS_*` /
  `MLFLOW_S3_ENDPOINT_URL` mapping already exists); `depends_on` postgres + minio.
- The stock `ghcr.io/mlflow/mlflow` image ships without `psycopg2` and `boto3` — add
  `infra/mlflow/Dockerfile` (`FROM ghcr.io/mlflow/mlflow:<pinned>` +
  `pip install psycopg2-binary boto3`). Verify against the pinned image first; drop the
  Dockerfile if unnecessary.
- Retire the SQLite `mlflow_data` volume usage; note the (pre-production) non-migration.

**Acceptance criteria.** `make dev-up` brings up a healthy MLflow UI backed by Postgres;
a smoke run logs params + an artifact that lands in the MinIO bucket.

### M29-T2 — Migration `0018_match_models`

**Description.** App-side model registry pointing at MLflow.

**Technical implementation.** Revision `0018_match_models.py` + model:
- `match_models`: `id` UUID PK; `profile_id` FK CASCADE; `status` native enum
  `match_model_status_enum(candidate, active, rejected, retired)`; `feature_extractor`
  VARCHAR (e.g. `tfidf_structured_v1`); `mlflow_run_id` / `mlflow_model_uri` VARCHAR NULL
  (null while training is in flight); `label_count` / `feedback_label_count` INTEGER;
  `holdout_mae` / `holdout_r2` NUMERIC NULL; `trained_at` NULL; `activated_at` NULL;
  timestamps. **Partial unique index** `uq_match_models_active_per_profile` on
  `(profile_id) WHERE status = 'active'`.
- `match_scores.model_version_id` UUID NULL FK `match_models(id) ON DELETE SET NULL` —
  the provenance discriminator used by feedback-clear (M28-T2).

**Acceptance criteria.** Two active models for one profile rejected by the DB; migration
up/down clean.

### M29-T3 — `packages/matching` ML: features, training, inference, registry

**Description.** The pure-ML layer behind a swappable extractor seam.

**Technical implementation.**
- `pyproject.toml` deps add: `scikit-learn`, `scipy`, `numpy`, `mlflow` (client). These
  are the repo's first ML deps — call out worker-image size growth in the README and PR.
- Contracts: `JobDoc` / `ProfileDoc` Pydantic models (title, description, enums, salary,
  languages, locations, skills, experience, education) — built app-side from ORM rows;
  the package stays ORM-free.
- Shared ordering: add `EDUCATION_ORDER` next to `CEFR_ORDER` in `opencareerbazaar_shared`
  (M26-T4) and refactor `_EDUCATION_ORDER` out of `services/clusters/service.py:32` to
  use it — the fit-features and the SQL filters must rank levels identically.
- `features.py`: `FeatureExtractor` Protocol — `name: str`,
  `fit(profile: ProfileDoc, jobs: Sequence[JobDoc])`, `transform(jobs) -> sparse matrix`.
  `TfidfStructuredExtractor` (`name="tfidf_structured_v1"`): `TfidfVectorizer` word
  n-grams (1,2) + `char_wb` (3,5) over `title + "\n" + description`, `hstack`ed with six
  dense code-computed fit-features (skills overlap ratio, experience-years fit, language
  fit via `CEFR_ORDER`, location/remote fit, education fit via `EDUCATION_ORDER`,
  salary-range overlap). An embeddings extractor is a later drop-in behind the same
  Protocol (out of scope).
- `training.py`: `RidgeMatchTrainer` — deterministic holdout split (hash of `cluster_id`,
  ~80/20), `Ridge(alpha=1.0)`, `sample_weight = feedback_sample_weight` (passed in;
  setting default 5.0) for feedback labels, returns fitted pipeline + holdout MAE/R².
- `inference.py`: `MatchPredictor` — predictions clipped to `[0, 1]`, quantized to 3dp;
  also exposes the six fit-feature values for the scored job (stored as model-row
  "subscores").
- `registry.py`: MLflow log (params: extractor name, alpha, label counts; metrics:
  MAE/R²; artifact: the pipeline) and load by `mlflow_model_uri`.

**Acceptance criteria.** Package tests only (no DB, MLflow file-store in tmp for the
registry test): extractor shape/determinism, trainer weighting (feedback label moves the
fit), holdout metrics reproducible, predictor clipping.

### M29-T4 — `train_match_model` task + first-train trigger + quality gate

**Description.** Assemble labels, train, evaluate against the incumbent, activate.

**Technical implementation.**
- Task `train_match_model(profile_id)` (queue `matching`) in `matching_tasks.py`:
  1. **Duplicate-train guard:** insert the `match_models` row with `status=candidate`
     (mlflow fields null) at task start; skip if a candidate younger than 1h exists.
     A crashed train leaves a stale candidate that ages out of the guard window; failed
     training marks it `rejected`.
  2. Labels: all `match_scores` for the profile — `label = score`,
     `is_feedback = (source = 'feedback' OR feedback IS NOT NULL)`; require
     `>= settings.matching_min_training_labels` (100) else mark candidate rejected + log.
  3. Build `ProfileDoc`/`JobDoc`s, train via `RidgeMatchTrainer` with
     `settings.matching_feedback_sample_weight` (5.0).
  4. **Quality gate:** evaluate candidate AND incumbent (when one exists) on the same
     holdout; candidate wins iff
     `candidate_mae <= incumbent_mae + settings.matching_retrain_mae_tolerance` (0.0).
     Loser → `rejected`.
  5. Log run + model to MLflow; fill `mlflow_run_id`/`mlflow_model_uri`/metrics/counts.
  6. Activation is transactional: incumbent `active → retired`, candidate
     `candidate → active` + `activated_at`.
- **First-train trigger** inside `dispatch_match_scoring` (M27-T6): for each finalized
  profile with a filter, no `active` model, and no candidate younger than 1h — when
  `count(match_scores) >= matching_min_training_labels`, enqueue `train_match_model`.
  (Retrains are drift-driven, M30.)

**Acceptance criteria.** Gate tests: worse candidate rejected + incumbent stays active;
first train activates; duplicate-guard blocks a second concurrent train; label-count
short-circuit.

### M29-T5 — Model takeover in `score_match`

**Description.** Once a profile has an active model, it scores instead of the LLM.

**Technical implementation.**
- In `score_match`: resolve the profile's `active` `match_models` row. If present, load a
  `MatchPredictor` through a **bounded process-level LRU cache** (keyed by model row id,
  size `MATCHING_MODEL_CACHE_SIZE=8`) — the worker image is shared across queues, so the
  cache must be small and bounded. Predict; upsert with `source=model`,
  `model_version_id`, `subscores` = the six fit-feature values (**documented: model-row
  subscores are fit-features, not LLM judgments**), `rationale=NULL`, prompt fields NULL.
- No active model → LLM path unchanged. Feedback rows still never overwritten.
- Model-load failure (MLflow/MinIO down) → log warning, **fall back to the LLM path**
  (a registry outage must not poison the scoring queue; hardened further in M30-T5).
- Worker + compose env: `MLFLOW_TRACKING_URI`, `AWS_*` / `MLFLOW_S3_ENDPOINT_URL` for the
  worker service (boto3 → MinIO artifact download).

**Acceptance criteria.** Takeover test with a fake registry/predictor; fallback-on-load-
failure test; feedback preservation unchanged; cache boundedness unit test.

### M29-T6 — Docs, compose, env

**Description.** Document the training/inference layer and publish its configuration.

**Technical implementation.** `docs/matching.md`: training lifecycle diagram
(candidate → active/rejected → retired), quality gate, extractor seam (how to add an
embeddings extractor), model-row subscores caveat, MLflow runbook incl. the init-script
caveat and smoke-test steps. `.env-example`: `MATCHING_MIN_TRAINING_LABELS`,
`MATCHING_FEEDBACK_SAMPLE_WEIGHT`, `MATCHING_RETRAIN_MAE_TOLERANCE`,
`MATCHING_MODEL_CACHE_SIZE`, `MLFLOW_POSTGRES_USER/PASSWORD/DB`.

**Acceptance criteria.** Every M29 env var in `.env-example` + docs; compose changes
documented.

---

## 10. M30 — Loop hardening

Branch: `feature/M30-loop-hardening`

### M30-T1 — Migration `0019_matching_drift` + prediction bookkeeping

**Description.** Store what the live model predicted at label time, so drift is measurable.

**Technical implementation.**
- Revision `0019_matching_drift.py`: `match_scores.model_predicted NUMERIC(4,3) NULL`,
  `match_scores.label_updated_at TIMESTAMPTZ NULL`; new table `match_trickle_state`
  (`profile_id` UUID PK FK CASCADE, `last_run_at TIMESTAMPTZ`).
- The feedback endpoint (M28-T2) and the LLM scoring path set both fields:
  `model_predicted` = the active model's prediction for the pair at label time (NULL when
  no active model), `label_updated_at = now`.

**Acceptance criteria.** Both write paths populate the fields (tests); migration clean.

### M30-T2 — Drift-triggered retrain + consolidated maintenance beat

**Description.** Retrain when enough fresh labels disagree with the live model — without
hot-looping on labels a rejected retrain already consumed.

**Technical implementation.**
- `check_drift(profile_id)` in `MatchScoringDispatchService` (or a sibling maintenance
  service): baseline =
  `GREATEST(active.trained_at, COALESCE(MAX(trained_at) FILTER (WHERE status='rejected'), '-infinity'))`
  — labels older than the last train attempt (accepted **or rejected**) never re-trigger
  (anti-hot-loop). Count `match_scores` where `label_updated_at > baseline`,
  `source IN (llm, feedback)`, `model_predicted IS NOT NULL`, and
  `abs(score - model_predicted) > settings.matching_drift_delta` (0.15). At
  `>= settings.matching_drift_min_labels` (25) → enqueue `train_match_model` (the M29
  quality gate still decides acceptance).
- New consolidated beat task `matching_maintenance`
  (`MATCHING_MAINTENANCE_INTERVAL_SECONDS=3600`, queue `matching`): runs drift checks for
  all profiles with an active model + the trickle dispatch (T3). The 5-minute
  `dispatch_match_scoring` tick keeps only scoring dispatch + first-train trigger.

**Acceptance criteria.** Hot-loop test: after a rejected retrain, the same divergent
labels do not re-trigger; a fresh divergent batch does; gate still applies.

### M30-T3 — LLM trickle

**Description.** Keep labels growing after model takeover: re-judge the model's
least-confident scores with the LLM, once per profile per day.

**Technical implementation.**
- In `matching_maintenance`: per finalized profile with an active model, when
  `match_trickle_state.last_run_at` is older than 24h — select
  `MATCHING_TRICKLE_DAILY_BUDGET=10` `match_scores` rows with `source=model` and
  `feedback IS NULL`, ordered by `ABS(score - 0.5) ASC` (least confident); enqueue
  `rescore_match_llm(score_id)` for each; update `last_run_at`.
- Task `rescore_match_llm` (queue `matching`): skip if feedback appeared meanwhile; set
  `model_predicted` = the row's current model score **before** overwriting (a free drift
  datapoint); run the LLM scorer; write score/subscores/rationale with `source=llm`,
  `label_updated_at=now`.
- Novelty prioritization (prefer unusual jobs over borderline ones) documented as future
  work in `docs/matching.md`.

**Acceptance criteria.** Budget + 24h window enforced; prior model score preserved as
`model_predicted`; feedback rows untouched; least-confident ordering tested.

### M30-T4 — Admin observability

**Description.** One admin view answering "is the matching loop healthy?".

**Technical implementation.**
- `GET /api/v1/admin/matching/overview` behind `require_admin`
  (`apps/api/app/core/auth.py:104`), registered on the admin router: per finalized
  profile — label counts by source, outbox depth (`queued`/`in_progress`/`failed`),
  active-model summary (extractor, holdout MAE/R², `trained_at`, `label_count`), current
  pending-drift count, last trickle run.
- `apps/web/src/app/admin/matching/page.tsx` + additions to
  `apps/web/src/features/admin/` following the existing admin module pattern (M24).

**Acceptance criteria.** Non-admin → 403; page renders per-profile rows; API test for
aggregate correctness on seeded data.

### M30-T5 — Failure hardening + full-loop integration test

**Description.** The loop degrades gracefully instead of wedging.

**Technical implementation.**
- Verify (and fix where needed) that the matching outbox and workers satisfy the
  failure-mode contracts below; the deliverable is the behavior **plus the tests that
  lock it in**.
- `tests/integration/test_matching_loop_e2e.py` — the whole loop with fakes and lowered
  thresholds: seed → LLM labels → first train → model takeover → feedback → drift retrain
  → trickle re-label; asserts source transitions and that feedback survives every stage.

**Acceptance criteria.**
- Poison-message test: a permanently failing `match_scoring_jobs` row stops being
  redriven once `OUTBOX_DRAIN_MAX_ATTEMPTS` is reached.
- Model-load failure degrades to the LLM path with a warning and does **not** fail the
  outbox row (MLflow outage ≠ scoring failure).
- A failed/exception-raising training run leaves the incumbent `active` and the candidate
  `rejected`.
- The full-loop integration test passes in `make test-integration`.

### M30-T6 — Final docs + env audit + runbook

**Description.** Close the documentation loop.

**Technical implementation.** `docs/matching.md`: end-to-end lifecycle narrative
(finalize → filter → LLM bootstrap → train → model takeover → feedback/drift/trickle);
configuration reference (§12 table mirrored); operational runbook — stalled outbox
diagnosis, failed-train triage, MLflow outage behavior, re-bootstrapping a profile
(delete scores + re-save filter). Audit: **every** `MATCHING_*`, `MLFLOW_POSTGRES_*`,
`LOG_MATCHING_LEVEL` var present in `.env-example` with the defaults from `config.py`.
`.env-example` adds: `MATCHING_DRIFT_DELTA`, `MATCHING_DRIFT_MIN_LABELS`,
`MATCHING_MAINTENANCE_INTERVAL_SECONDS`, `MATCHING_TRICKLE_DAILY_BUDGET`.

**Acceptance criteria.** Env audit passes (spec table ⊆ `.env-example`); runbook covers
the four failure modes above.

---

## 11. Design risks & notes

- **Watermark over `enhancer_jobs` vs pipeline coupling.** The dispatch tick watermarks
  `enhancer_jobs.completed_at` instead of having the enhancement stage enqueue matching
  work. Rationale: enhancement stays matching-agnostic (no fan-out logic in the pipeline
  hot path), and the tick is idempotent/self-healing. Cost: up to
  `MATCHING_DISPATCH_INTERVAL_SECONDS` scoring latency — acceptable.
- **Re-merged clusters are not re-scored in v1.** A re-merge re-runs enhancement, so the
  cluster re-enters the candidate window, but the existing-score check skips it. Future:
  compare `job_clusters.merged_at` vs `match_scores.scored_at` to re-score stale rows.
- **Cap semantics.** `MATCHING_PROFILE_SCORING_CAP` bounds the *backfill burst* on filter
  save only; the continuous tick is an uncapped delta (small in steady state). A very
  broad filter simply never scores its long tail — visible in the stats endpoint.
- **Language filter EXISTS vs coverage.** SQL filter = "any requested language matches at
  the required level"; whether the *candidate* covers all *job-required* languages is the
  LLM `languages` subscore. Documented in `docs/matching.md`.
- **Feedback clear/restore.** Restoration recomputes from preserved `subscores` with
  *current* weights (not the historical score), and provenance restores via the
  `model_version_id` discriminator. Model-row subscores are fit-features — after clearing
  feedback on a model row, the recomputed value is a weighted fit-feature average; the
  daily trickle or next retrain corrects it. Accepted v1 roughness.
- **Stored-filter validation drift.** `profile_match_filters.filters` re-parses through
  `ClusterFilters` on read; if a future migration removes an enum value, reads 422.
  Default: strict parse + 422 with a clear message ("re-save your match filter").
  Lenient-drop (ignore unknown values) noted as an alternative; strictness preferred —
  silent filter widening scores unwanted jobs.
- **PG enum irreversibility.** `ADD VALUE 'finalized'` cannot be rolled back; the
  downgrade documents this. Acceptable pre-production.
- **MLflow image + init caveat.** Stock image lacks `psycopg2`/`boto3` (custom Dockerfile,
  pinned tag) and postgres init scripts don't run on existing volumes (manual one-liner in
  the runbook). Both are deploy-time footguns, hence documented twice (T1 + runbook).
- **Full-refit scalability.** Ridge + TF-IDF full refit is seconds up to ~50k labels per
  profile — no incremental training needed at this scale.
- **Worker memory.** ML deps + model LRU cache live in the shared worker image; the cache
  is bounded (`MATCHING_MODEL_CACHE_SIZE`) and ridge/TF-IDF artifacts are small (MBs).
  Revisit if an embeddings extractor lands.

## 12. Configuration reference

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
| `MATCHING_MODEL_CACHE_SIZE` | `8` | M29 | Per-process predictor LRU size |
| `MLFLOW_POSTGRES_USER` / `_PASSWORD` / `_DB` | — | M29 | MLflow tracking DB (init script) |
| `MATCHING_DRIFT_DELTA` | `0.15` | M30 | Label-vs-prediction divergence threshold |
| `MATCHING_DRIFT_MIN_LABELS` | `25` | M30 | Divergent labels needed to retrain |
| `MATCHING_MAINTENANCE_INTERVAL_SECONDS` | `3600` | M30 | Maintenance beat (drift + trickle) |
| `MATCHING_TRICKLE_DAILY_BUDGET` | `10` | M30 | LLM re-labels per profile per day |

(Existing, reused: `MLFLOW_TRACKING_URI`, `MLFLOW_ARTIFACT_ROOT`, `OUTBOX_*`,
`DEFAULT_CHAT_MODEL`, `LITELLM_*`, `S3_*`.)

## 13. Definition of done

- All five milestone branches squash-merged in order; each branch leaves `master`
  deployable (migrations sequential `0015`–`0019`, no cross-milestone dead code).
- Every ticket's acceptance criteria hold; `make test`, `make test-packages`,
  `make test-integration`, `make lint` green per branch.
- The 11 decisions in §4 are each traceable to shipped behavior.
- Every env var in §12 exists in `.env-example`; `docs/matching.md` covers lifecycle,
  scoring, training, operations; egress disclosure present in docs **and** UI.
- The three matching integration tests (`test_matching_e2e.py`,
  `test_matching_feedback_e2e.py`, `test_matching_loop_e2e.py`) pass.