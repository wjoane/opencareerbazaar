# Single-call LLM enhancement step — design

**Date:** 2026-06-22
**Status:** Approved (design); pending implementation plan
**Milestone:** M15
**Scope:** `packages/normalization`, `packages/ai`, `apps/api` (workers, services, models, migration), `config`

## Problem

The `llm` strategy added in M11 runs **once per field**. A field that uses it
renders a dedicated versioned prompt (`packages/ai/.../prompts/library/normalization/<field>.yaml`)
and makes its own completion call. In `config/portals.example.yml` a single
portal wires ~19 fields to `strategy: llm` (`seniority`, `remote_policy`,
`work_from_anywhere`, `wfa_days_per_year`, `timezone_overlap_hours`,
`relocation_offered`, `visa_sponsorship`, `experience_min_years`,
`experience_max_years`, `education_min`, `language_of_listing`, `category`,
`job_department`, `skills_raw`, `contract_term`, `employment_type`, `job_team`,
`salary_equity`, `salary_commission`).

Consequences:

- **One job posting triggers ~19 completion calls**, each re-sending essentially
  the same `description_plain` and differing only in which field it asks for.
  This is slow and wasteful — the model reads the same description ~19 times.
- LLM latency is incurred **inside the normalization task**, on the synchronous
  path between scrape-normalize and dedup.

The waste is in using a per-field call for *many* fields, not in the strategy
itself: a per-field `llm` call still makes sense for a single field that warrants
a dedicated model. The fix is to add a bulk path, not to delete the per-field one.

## Goal

1. Add a **single-call enhancement step** that fills every still-missing
   enhanceable field at once, and route the bulk of LLM-derived fields to it
   (instead of one completion call per field). **Keep the per-field `llm`
   strategy available** for fields that warrant a dedicated model — e.g. a future
   locally hosted, fine-tuned model for one specific field, run inside
   normalization ahead of the generic enhancement step.
2. Run that call as a **decoupled stage after normalization persists**, with its
   own retryable outbox job, so deterministic normalization stays fast and the
   LLM stage can fail/retry independently.
3. **Auto-compose** the single prompt from the per-field prompt specs already in
   `packages/ai`, so field semantics stay DRY and versioned in one place.
4. **Parse the response with the existing `jsonpath` extractor** and a coercion
   registry, reusing the normalization machinery rather than building a parallel
   parser. The per-field prompts already emit canonical enum values, so no
   `enum_mapping` step is needed.

## Non-goals

- **New canonical fields or schema columns on `job_versions`.** Every target
  column already exists from `0002_canonical_schema.py`; enhancement only fills
  the ones normalization left `NULL`.
- **Gateway-tier structured-output / JSON mode.** The gateway stays text-only
  (`complete_text`); JSON extraction is a domain concern of the enhancement step.
- **Re-running enhancement to overwrite values normalization already produced.**
  Enhancement is gap-filling only; it never touches a non-`NULL` column.
- **Company sub-fields** (`website_url`, `hq_country_iso2`, …). Same producer
  gap as M11; still deferred.
- **Per-field dependency ordering / batching across postings.** One call per
  posting; no cross-posting batching.

## Decisions (locked)

1. **Execution model:** a **separate, decoupled Celery task** with its own
   `enhancer_jobs` outbox, running **after** normalization persists and **before**
   dedup. (Not an in-line stage of the normalize task.)
2. **Task chain:** `normalize → enhance → dedup`, sequential. The dedup outbox
   row + enqueue **move out of normalization into the enhance task**, so a version
   is never clustered before it is fully populated.
3. **Uniform enhance task:** the enhance task runs for **every** persisted
   version, even when the portal has no `enhancement` config. In that case it is a
   fast no-op whose only job is to hand off to dedup. "Who enqueues dedup" lives
   in exactly one place.
4. **Prompt assembly:** **auto-composed** from the existing per-field prompt
   YAMLs (`description` + `allowed_outputs` + `refusal_output`) plus a per-portal
   **scaffold** prompt; the model returns one JSON object keyed by field name.
5. **Parsing:** the JSON response is wrapped as an extractor envelope and parsed
   with the existing `jsonpath` extractor (`path: raw.<field>`), then coerced via a
   new `ENHANCEMENT_FIELD_COERCERS` registry (a superset of
   `CANONICAL_FIELD_COERCERS`). Every per-field prompt's `allowed_outputs` are the
   canonical enum values plus the refusal token (which coerces to `NULL`), so no
   `enum_mapping` step is needed — that is explicitly out of scope.
6. **Keep the per-field `llm` strategy.** `ExtractionStrategy.LLM`,
   `extractors/llm.py`, and its wiring in `pipeline.py` stay. Normalization and
   enhancement are **complementary**: a field filled by a per-field `llm` strategy
   during normalization is no longer NULL, so gap-detection skips it — leaving room
   to slot a future fine-tuned per-field model into normalization ahead of the
   generic enhancement call. The default portal configs **move the bulk of
   LLM-derived fields out of per-field `llm` into the `enhancement:` block** (that
   is where the call-amplification win comes from), but `strategy: llm` remains a
   valid, documented per-field option. The per-field prompt YAMLs are the
   composer's source of truth **and** keep serving the per-field strategy.
7. **Code placement:** the enhancement pipeline lives **in
   `packages/normalization`** (`enhancement/`), reusing extractors, coercers, and
   contracts. It may import `jobfitengine_ai` and `jobfitengine_llm_gateway`
   (allowed by the M14 package-dependency rule). The Celery task, `EnhancerJob`
   model, and DB service live in `apps/api` (mirroring normalization).
8. **Provenance, not new columns:** enhancement provenance is recorded in
   `extraction_metadata` (per field) and `enhancer_version` in
   `extraction_metadata._meta`. No widening of `job_versions`.

## Architecture

```
normalize_listing  (apps/api worker)
  ── NormalizationPipeline.run ──▶ NormalizedJobVersion  (deterministic + optional per-field llm)
  ── NormalizationService.persist ──▶ job_versions row
        └── creates EnhancerJob(PENDING)        (was: DedupJob)
  ── enqueue enhance_version ──────────────────────────────┐
                                                           ▼
enhance_version  (apps/api worker)  ── owns its txn + lifecycle ──
  load job_version row + portal enhancement config
  ── identify gaps (configured fields ∩ NULL columns) ──
        │ no gaps ──────────────────────────────────────────┐
        ▼ gaps                                               │
  EnhancementPipeline.run (packages/normalization/enhancement)│
     ├── jobfitengine_ai  EnhancementPromptBuilder            │
     │       compose(scaffold_key, gap_fields, content) ──▶ prompt + key schema
     ├── jobfitengine_llm_gateway  CompletionClient.complete_text  (ONE call)
     ├── tolerant JSON parse ──▶ ExtractorContext(raw=parsed_json)
     ├── per field: JsonPathExtractor (path raw.<field>) [+ enum_mapping]
     └── CANONICAL_FIELD_COERCERS ──▶ typed values
  ── update only still-NULL columns + extraction_metadata ──
  ── creates DedupJob(PENDING) + enqueue deduplicate_version ─┘
                                                           ▼
deduplicate_version  (unchanged)
```

Strict downward layering is preserved: the gateway never learns domain
vocabulary; the prompt package never imports normalization; the enhancement
module reuses normalization internals and depends downward on `ai` + gateway.

## Component changes

### 1. `packages/ai` — `EnhancementPromptBuilder`

- New module `src/jobfitengine_ai/prompts/compose.py` (exported from
  `jobfitengine_ai.prompts`).
- `EnhancementPromptBuilder.build(scaffold_key: str, field_keys: Sequence[str],
  content: Mapping[str, str]) -> ComposedPrompt`:
  - Loads the scaffold `PromptTemplate` (per-portal, via `get_prompt`).
  - For each `field_key`, loads its per-field `PromptTemplate` and renders a
    compact spec block from `description` + `allowed_outputs` + `refusal_output`
    (ignores the field template's own `input_vars`/`template` — content is shared
    and supplied once via the scaffold).
  - Renders the scaffold with `{job_content}` (and any scaffold-declared content
    vars such as `title`) and the composed `{field_specs}` block.
  - Returns `ComposedPrompt(prompt: str, version: int, model: str | None,
    expected_keys: tuple[str, ...], allowed_outputs: Mapping[str, tuple[str,...]])`.
- Scaffold prompt(s): `library/enhancement/default.yaml` with
  `input_vars` covering the content placeholders + `{field_specs}`, declaring the
  JSON output contract and the per-field null/refusal convention. Optional
  `model` honored (M12 per-prompt override).
- Pure, never imports normalization; `build` takes plain mappings.
- Tests: compose N field specs → expected prompt text + `expected_keys`; unknown
  field key / unknown scaffold → `PromptError`; cache behavior.

### 2. `packages/normalization` — enhancement pipeline (per-field `llm` retained)

New `src/jobfitengine_normalization/enhancement/`:

- `pipeline.py` — `EnhancementPipeline`:
  - Constructed with `completion_client`, `completion_model`, `enhancer_version`,
    and the shared `EnumFuzzyDefaults` (for any `enum_mapping` parse chains).
  - `run(*, version_fields: Mapping[str, Any], content: Mapping[str, str],
    config: EnhancementConfig) -> EnhancementResult`:
    1. `gaps = [f for f in config.fields if _is_blank(version_fields.get(f))]`;
       empty → `EnhancementResult(updated={}, meta={}, errors=[])` (no-op).
    2. `composed = EnhancementPromptBuilder().build(config.prompt_key, gaps, content)`.
    3. `text = client.complete_text(model=composed.model or self._model,
       prompt=composed.prompt, timeout_seconds=config.timeout_seconds)`.
    4. `parsed = parse_json_object(text)` (tolerant; below). Failure → log + return
       empty result with a single `ExtractionError`. Never raises, never logs text.
    5. For each gap field: run `JsonPathExtractor` (spec
       `{strategy: jsonpath, path: raw.<field>}`) against
       `ExtractorContext(raw=parsed, envelope={"raw": parsed})`, then
       `ENHANCEMENT_FIELD_COERCERS[field]`. A missing JSON key leaves the field
       NULL; non-blank raw that coerces to `None` → field stays NULL +
       `ExtractionError(reason="enhancement value could not be coerced")`.
    6. Return `updated` (field → typed value, only successfully coerced), `meta`
       (field → provenance entry), `errors`.
- `json_parse.py` — `parse_json_object(text) -> dict | None`: strips ``` fences,
  locates the first balanced `{...}`, `json.loads`; returns `None` on failure.
  Pure, well-tested in isolation.
- `config.py` additions — `EnhancementConfig(BaseModel, frozen, extra="forbid")`:
  `prompt_key: str`, `timeout_seconds: float | None = None`, `fields: list[str]`
  (non-empty; each must be a key in `ENHANCEMENT_FIELD_COERCERS` and have a
  `normalization/<field>` prompt). A new top-level loader
  `load_enhancement_configs(path) -> dict[str, EnhancementConfig]` reads the
  `enhancement:` block per portal (sibling to `load_normalization_configs`;
  portals without the block are skipped).
- `normalizers/coerce.py` gains `ENHANCEMENT_FIELD_COERCERS` — a superset of
  `CANONICAL_FIELD_COERCERS` adding the fields whose canonical coercion lives in
  `_assemble` today (`employment_type`, `contract_term`, `remote_policy` via
  `make_enum_coercer`; `category`, `job_team`, `job_department`, `skills_raw` via
  `to_clean_str`; `salary_equity`, `salary_commission` via `to_bool`). Used only by
  the enhancement pipeline; `CANONICAL_FIELD_COERCERS` and normalization behavior
  are untouched.

Retained / unchanged (the per-field `llm` path stays):

- `extractors/llm.py`, `LLMExtractor`, and `ExtractionStrategy.LLM` are **kept**
  and remain wired in `NormalizationPipeline`.
- `NormalizationPipeline.__init__` **keeps** its `completion_client` and
  `completion_model` parameters; the normalize worker keeps passing them. The
  enhance worker builds its **own** completion client for the generic call (the
  two tasks run in separate processes).
- `packages/normalization/pyproject.toml`: `jobfitengine_ai` and
  `jobfitengine_llm_gateway` stay runtime deps (used by both the `llm` extractor
  and the enhancement pipeline).

### 3. `apps/api` — model, migration, service, task, wiring

- **Model:** `EnhancerJob` in `app/models/ingestion.py` mirroring `NormalizerJob`
  (`job_version_id` FK unique, `status`, `attempts`, `last_error`,
  `enqueued_at`/`started_at`/`completed_at`, status index). Statuses
  `queued|in_progress|completed|failed|skipped` (skipped = no-op / no config).
- **Migration:** new Alembic revision creating `enhancer_jobs`. No `job_versions`
  changes.
- **`NormalizationService.persist`:** replace the `DedupJob(PENDING)` creation
  (`service.py:166`) with `EnhancerJob(PENDING)`.
- **`normalize_listing_callable`:** enqueue `enhance_version` instead of
  `deduplicate_version`. It keeps building the completion client and passing
  `completion_client`/`completion_model` to `NormalizationPipeline` (the per-field
  `llm` strategy still runs here).
- **New `app/workers/enhancement_tasks.py`** — `enhance_version_callable` +
  `enhance_version` task, lifecycle mirroring `normalize_listing_callable`:
  - Own session + transaction; `in_progress`/`attempts`/`last_error`/`completed_at`
    bookkeeping committed before work.
  - Load `job_version`, its `Job`/`IngestionPortal`, the portal's
    `EnhancementConfig` (absent → skip straight to dedup hand-off).
  - Build `content` from the row (`description_plain`, `title`).
  - Build a `LiteLLMCompletionClient` (same settings as today's normalize worker),
    run `EnhancementPipeline.run`, and `UPDATE` only the still-`NULL` target
    columns + merge provenance into `extraction_metadata` + append
    `extraction_errors`.
  - On success **and** on the no-op/no-config path: create `DedupJob(PENDING)` +
    `deduplicate_version.delay(version_id)` (single dedup-enqueue site).
  - On LLM/parse failure: log, leave gaps `NULL`, **still hand off to dedup**
    (enhancement failure is non-fatal). Config-load errors are permanent
    (no autoretry), matching `NormalizationConfigError`.
- **`app/core/config.py`:** no new settings (reuse `litellm_*`,
  `default_chat_model`, `llm_completion_timeout_seconds`). `enhancer_version` is a
  module-level constant `ENHANCER_VERSION` in `enhancement_tasks.py`, mirroring
  `NORMALIZER_VERSION` in `normalization_tasks.py`.

### 4. `config/` + docs

- `config/portals.example.yml` + `config/portals.yml`: move the bulk of the
  `strategy: llm` field entries into a new `enhancement:` block per portal
  (name-only shorthand, `prompt_key: enhancement/default`). Keep **one**
  illustrative field on per-field `strategy: llm` to document that the path
  remains supported.
- `config/portals-yml-reference.md`: **keep** the `llm` strategy section (now
  noting it is the per-field path, complementary to enhancement) and **add** the
  `enhancement:` block section (`prompt_key`, optional `timeout_seconds`, `fields`
  shorthand vs. explicit parse chains, JSON-key=field-name default, composition
  from per-field prompts, and the gap-fill precedence relative to per-field `llm`).
- READMEs: `packages/normalization/README.md` (enhancement stage; per-field `llm`
  still supported), `packages/ai/README.md` (`EnhancementPromptBuilder`, scaffold
  prompts),
  `docs/components/normalization/*`. `.env-example` unchanged unless a new knob
  lands.

## Config surface (worked example)

```yaml
# portal entry
normalization:
  fields:
    title:            [{strategy: jsonpath, path: raw.title}]
    description_plain: [{strategy: jsonpath, path: raw.description_plain}]
    employment_type:                       # deterministic stays in normalization
      - strategy: enum_mapping
        path: raw.commitment
        mapping: {Full-time: full_time, Part-time: part_time}
    category:                              # per-field llm still supported, e.g. a
      - strategy: llm                      # future fine-tuned model; runs during
        prompt_key: normalization/category # normalization, ahead of enhancement.
                                           # Filled here => not a gap => skipped by
                                           # the generic enhancement call.
enhancement:
  prompt_key: enhancement/default
  fields:                                  # plain list; JSON key = field name,
    - seniority                            # parsed via jsonpath raw.<field> then
    - remote_policy                        # ENHANCEMENT_FIELD_COERCERS[<field>]
    - relocation_offered
    - work_from_anywhere
```

## Data flow (worked example)

```
job_versions row (seniority = NULL, remote_policy = NULL, title set, description set)
  ── gap detect ──▶ gaps = [seniority, remote_policy]
  ── EnhancementPromptBuilder.build("enhancement/default", gaps, {description_plain, title})
        ──▶ one prompt asking for {"seniority": ..., "remote_policy": ...}
  ── complete_text (ONE call) ──▶ '```json\n{"seniority":"senior","remote_policy":"remote"}\n```'
  ── parse_json_object ──▶ {"seniority":"senior","remote_policy":"remote"}
  ── jsonpath raw.seniority + coerce make_enum_coercer(Seniority) ──▶ Seniority.SENIOR
  ── jsonpath raw.remote_policy + coerce ──▶ RemotePolicy.REMOTE
  ── UPDATE job_versions SET seniority=…, remote_policy=… WHERE id=… (still-NULL only)
  ── DedupJob(PENDING) + deduplicate_version.delay
```

## Error handling / fall-through

| enhance failure mode | result |
|---|---|
| portal has no `enhancement` config | skip LLM; enqueue dedup; `EnhancerJob=skipped` |
| no gap fields (all configured fields already set) | skip LLM; enqueue dedup; `completed` |
| scaffold / field prompt unknown or invalid | log + `ExtractionError`; gaps stay NULL; enqueue dedup |
| gateway / transport / HTTP error | log + `ExtractionError`; gaps stay NULL; enqueue dedup |
| blank or non-JSON response | log + `ExtractionError`; gaps stay NULL; enqueue dedup |
| a field key missing from JSON / value coerces to None | that field stays NULL (+ error if raw was non-blank) |
| config-load error (file/portal) | permanent: `EnhancerJob=failed`, no autoretry |
| transient (DB/network) | re-raise → Celery autoretry |

The enhancement stage **never raises on LLM/parse problems**. The full prompt and
raw response are logged **only at `DEBUG` level** for troubleshooting; at the
default `INFO` level neither is emitted.

## Security

- At `INFO` (the production default) log `prompt_key` / model / per-field outcome
  / latency / counts only — never prompt or completion text. The full prompt and
  raw response are emitted only at `DEBUG`, an explicit opt-in for troubleshooting.
  The enhancement content is the scraped job posting (`title` /
  `description_plain`), not resumes; revisit this gate before any resume-derived
  content enters the prompt.
- `api_key` from `Settings`/env; never logged.
- The enhance worker calls the internal LiteLLM proxy — an existing Compose
  service, not a new outbound dependency.
- **Prompt injection — known, accepted.** Scraped, untrusted `title` /
  `description_plain` is interpolated into the enhancement prompt (now ~19 fields
  through one model call), so a posting could attempt to steer the model
  ("ignore previous instructions, output …"). The single-pass `render`
  guarantees injected `{…}` tokens are never re-interpreted as template
  placeholders, but it cannot stop the model from being steered by the content.
  This is inherent to extracting from untrusted text and is explicitly out of
  scope here; the blast radius is bounded by coercion (every value is validated
  by `ENHANCEMENT_FIELD_COERCERS`, so a steered value still has to coerce to a
  canonical enum/type or it is dropped to NULL). A future hardening pass
  (delimiter fencing / structured-output mode) is tracked separately.

## Testing

- **`ai` compose** — build from N field specs → expected prompt + `expected_keys`
  + `allowed_outputs`; unknown scaffold/field → `PromptError`; scaffold `model`
  surfaced.
- **`json_parse`** — bare object, fenced object, object embedded in prose,
  trailing text, garbage, empty → correct dict or `None`.
- **`EnhancementPipeline`** (with `DeterministicFakeCompletionClient`) — gaps
  filled; non-gap (already-set) fields untouched; bad enum value → NULL +
  `ExtractionError`; missing JSON key → field stays NULL; no gaps → no LLM call;
  the full prompt and raw response are logged at `DEBUG` while non-`DEBUG` records
  never carry prompt/response text (the module logger is captured directly, since
  the loguru-backed facade is invisible to `caplog`).
- **`enhance_version` task** — happy path updates only NULL columns + writes
  provenance + enqueues dedup; no-config path is a skip that still enqueues dedup;
  gateway failure leaves gaps NULL but still enqueues dedup; config error →
  `failed`, no enqueue; lifecycle/`attempts` bookkeeping.
- **chain ordering** — `normalize_listing_callable` now creates `EnhancerJob`
  (not `DedupJob`) and enqueues `enhance_version`; dedup is enqueued only by the
  enhance task.
- **complementarity** — a field produced by a per-field `llm` strategy during
  normalization is non-NULL and therefore excluded from enhancement gaps (so it is
  not re-asked in the generic call); the existing per-field `llm` extractor tests
  and normalization golden/smoke tests keep passing unchanged.
- No real LLMs anywhere (AGENTS testing conventions).

## Trade-offs / accepted consequences

- **Extra task hop for no-enhancement portals.** The enhance task always runs,
  even as a no-op, to keep dedup-enqueue ownership single-sited. Accepted: the
  no-op is cheap (one row read + one enqueue).
- **Dedup-enqueue ownership moves.** From the normalize worker to the enhance
  worker; the outbox/retry-drain symmetry (`normalizer_jobs → enhancer_jobs →
  dedup_jobs`) is preserved.
- **Two complementary LLM paths coexist.** The per-field `llm` strategy (inside
  normalization) and the generic single-call enhancement step. More surface to
  document and reason about, but it preserves the option of a dedicated per-field
  (e.g. fine-tuned) model and keeps the config contract additive — `strategy: llm`
  is not removed. Default configs route the bulk of fields to enhancement to get
  the call-amplification win.
- **One model for the generic call.** The enhancement call uses a single model
  (the scaffold prompt's `model`, M12 override) for all gap fields. Per-field model
  tuning is **not** lost: a field that needs a dedicated model stays on the
  per-field `llm` strategy in normalization. The trade is per-call simplicity for
  the bulk vs. one model choice across those bulk fields.
- **Composed-prompt size grows with gap count.** Bounded by the per-field spec
  blocks (description + allowed_outputs), far smaller than re-sending the
  description ~19×. Net token reduction.
- **In-place column update on an existing version.** Enhancement mutates the
  just-written `job_version` row (same `content_hash`, gap-fill only). Consistent
  with "store versions" — it completes the current version, never rewrites
  history.

## Phasing / commit order

Small, reviewable commits. 1–2 are independent; 3 depends on 1–2; 4 depends on 2–3.

1. `ai`: `EnhancementPromptBuilder` + `compose` + scaffold `enhancement/default`
   prompt + tests.
2. `normalization`: `enhancement/` pipeline + `json_parse` + `EnhancementConfig`
   loader + tests (uses `DeterministicFakeCompletionClient`, no DB).
3. `config` + docs: route the bulk of LLM-derived fields into the new
   `enhancement:` block in the portal configs (keep one per-field `llm` example);
   update `portals-yml-reference.md` and READMEs. The per-field `llm` strategy,
   extractor, and its tests are untouched.
4. `apps/api`: `EnhancerJob` model + migration + `enhance_version` task +
   `NormalizationService`/worker rewiring (`EnhancerJob` instead of `DedupJob`,
   enqueue `enhance_version`) + task/chain tests.

## Definition of done (AGENTS.md)

- `make test` / `make lint` green.
- Public interfaces documented (compose builder, enhancement config block,
  `enhance_version` task; the retained per-field `llm` strategy re-documented as
  complementary).
- Alembic migration included for `enhancer_jobs`; no `job_versions` change.
- The scaffold prompt carries the JSON output contract + per-field refusal/null
  convention; composition + parser tests are separate from prompt wording.
- Security reviewed: no PII / prompt / response logging.
- `.env-example` updated only if a new knob is introduced.

## Notes on working-tree state

Branch `feature/M15-llm-enhancement-step` off `master`; clean tree at design
time. The migration adds `enhancer_jobs` only — every target `job_versions`
column already exists from `0002_canonical_schema.py`.
