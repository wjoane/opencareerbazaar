# LLM completion extractor — design

**Date:** 2026-06-05
**Status:** Approved (design); pending implementation plan
**Scope:** `packages/llm_gateway` (new), `packages/ai` (new), `packages/normalization`, `apps/api`, `config`

## Problem

The normalization pipeline can only populate canonical fields with deterministic
extractors (`jsonpath`, `regex`, `html_to_text`, `enum_mapping`, …). The `llm`
strategy is a deliberate **stub** (`extractors/llm.py`) that always returns
`found=False` so configs validate but nothing is extracted.

Two consequences:

- Many canonical `job_versions` fields are **modeled and persisted but never
  produced** by the pipeline. The contract (`NormalizedJobVersion`), the ORM
  (`canonical.py`), the migration (`0002_canonical_schema.py`), and the
  persistence mapping (`normalization/service.py:114-160`) all carry
  `language_of_listing`, `seniority`, `work_from_anywhere`, `wfa_days_per_year`,
  `timezone_overlap_hours`, `relocation_offered`, `visa_sponsorship`,
  `experience_min_years`, `experience_max_years`, `education_min`, and `skills`,
  but `_assemble()` / `run()` never emit them, so they are always `NULL`.
- There is **no completion (prompt → string) gateway**. The only gateway is the
  embeddings client on the unmerged `feature/M4-*` branches
  (`packages/llm_gateway/`, `EmbeddingClient` only). Its README explicitly
  defers the chat client to "when the LLM-labelling component lands."

## Goal

1. Add a minimal **completion gateway** (`prompt → string`) that routes to a
   local model or a remote provider purely by configuration, via the LiteLLM
   proxy already running in Compose.
2. Implement the real **`llm` extractor** that calls the gateway with a
   **versioned prompt**, with placeholder templating from already-extracted
   fields.
3. **Wire the full `job_versions` direct field set** through the pipeline so any
   extractor (deterministic or `llm`) can populate them.

## Non-goals

- **Company sub-fields** (`company.website_url`, `hq_country_iso2`,
  `company_size_bucket`, `company_type`). The same producer gap exists for them,
  but `job_versions` excludes the `companies` table. Deferred.
- **Structured (JSON / Pydantic) LLM outputs.** The `llm` strategy returns text;
  canonicalization stays with `enum_mapping` + coercion. Structured outputs are
  the future labeling component's concern (AGENTS.md "structured outputs for
  labeling/extraction").
- **Gateway-tier retry orchestration.** Per-call timeout only; no internal
  retry. Consistent with the embedding gateway's documented policy (the caller
  owns retry).
- **Merging the M4 embedding gateway.** Separate effort; this package is built so
  the two surfaces reconcile cleanly (see §1).
- **New infrastructure or RAG/agents/evaluators.** The LiteLLM proxy, Ollama, and
  the `LITELLM_*` / `DEFAULT_CHAT_MODEL` env vars already exist on `master`.

## Decisions (locked)

1. **Gateway location:** new minimal `packages/llm_gateway/` on `master`, chat
   surface only, mirroring the M4 embedding structure (same `LLMGatewayError`
   base, same timeout / no-retry policy) so the two surfaces reconcile when M4
   merges.
2. **Strategy name:** reuse the existing `llm` strategy (`ExtractionStrategy.LLM
   = "llm"`). No new `llm_prompt`.
3. **Field wiring:** all `job_versions` direct canonical fields; company
   sub-fields deferred.
4. **Prompts:** versioned YAML under `packages/ai/prompts` (new `jobfitengine_ai`
   package); portal config references them by `prompt_key`. Honors AGENTS.md
   ("Keep LLM prompts versioned in `packages/ai/prompts`").

## Architecture

Strict downward layering. The transport package never learns domain vocabulary;
the prompt package never imports normalization.

```
packages/normalization  (domain)
  extractors/llm.py
     ├── jobfitengine_ai.prompts        get_prompt(key) -> PromptTemplate   (artifacts)
     │       └── render(values: dict) -> str         (no normalization import)
     └── jobfitengine_llm_gateway       CompletionClient  (transport, pydantic+httpx only)
             └── LiteLLMCompletionClient -> LiteLLM proxy -> Ollama / vLLM / external
             OR  DeterministicFakeCompletionClient (tests)
```

The gateway client is **injected** at the composition root
(`normalization_tasks.py`) from `Settings`, mirroring how `EnumFuzzyDefaults` is
built today. The pipeline accepts it as an **optional** constructor argument so
the ~25 existing `NormalizationPipeline(normalizer_version=…)` test sites keep
working (no client ⇒ the `llm` extractor falls through exactly like the stub).

## Configuration surface

### Env / Settings

| Env var | Settings field | Type | Default | Status |
|---|---|---|---|---|
| `LITELLM_BASE_URL` | `litellm_base_url` | str | `http://litellm:4000` | exists |
| `LITELLM_MASTER_KEY` | `litellm_master_key` | str \| None | `None` | in `.env-example`; **bind to `Settings`** |
| `DEFAULT_CHAT_MODEL` | `default_chat_model` | str | `ollama/llama3.1` | in `.env-example`; **bind to `Settings`** |
| `LLM_COMPLETION_TIMEOUT_SECONDS` | `llm_completion_timeout_seconds` | float | `30.0` | **new** (`.env-example` + `Settings`) |

No DB migration. No new outbound dependency (the LiteLLM proxy is an existing
internal Compose service).

### Portal config contract change (public)

`FieldStrategy` (`packages/normalization/.../config.py`):

- **Remove** `prompt: str | None` (unused by the stub).
- **Add** `prompt_key: str | None = None`.
- Keep `timeout_seconds: float | None` (per-call override).

Because `FieldStrategy` is `extra="forbid"`, an inline `prompt:` key now raises a
clear validation error — intended. `LLMNormalizationConfig.prompt_key`
(portal-level) is **superseded** by per-field `prompt_key`; left in place and
documented as unused, cleanup deferred (no silent removal).

### Prompt artifact schema (YAML)

```yaml
# packages/ai/src/jobfitengine_ai/prompts/library/normalization/work_from_anywhere.yaml
key: normalization/work_from_anywhere
version: 1
description: Classify whether a job allows work-from-anywhere.
input_vars: ["extracted.description_plain"]          # input contract
allowed_outputs:                                      # output schema
  ["Can not tell", "Not it does not", "Yes unrestricted", "Yes with restrictions"]
refusal_output: "Can not tell"                        # refusal condition
template: |
  Based on the following job description, say whether the job allows work from
  anywhere. Answer with exactly one of: 'Can not tell', 'Not it does not',
  'Yes unrestricted', 'Yes with restrictions'.

  Job description:
  {extracted.description_plain}
```

## Component changes

### 1. `packages/llm_gateway/` (new package)

- `pyproject.toml` — `jobfitengine_llm_gateway`, deps `pydantic` + `httpx`.
- `src/jobfitengine_llm_gateway/__init__.py` — public exports.
- `clients/base.py` — `CompletionClient` Protocol:
  `complete(request: CompletionRequest) -> CompletionResponse` and a convenience
  `complete_text(*, model: str, prompt: str, timeout_seconds: float | None = None) -> str`.
- `clients/litellm.py` — `LiteLLMCompletionClient(*, base_url, api_key=None,
  timeout_seconds=30.0, transport=None)`. `POST {base}/chat/completions` with
  `{"model", "messages": [{"role": "user", "content": prompt}]}`; returns
  `choices[0].message.content`. Raises `CompletionError` (with
  `provider_status`/`provider_detail`) on `httpx.HTTPError`, non-200, non-JSON,
  or missing/empty `choices`. Context-manager + `close()`.
- `clients/fake.py` — `DeterministicFakeCompletionClient(*, default_response,
  responses: dict[str, str] | None = None)`: returns the first `responses` value
  whose key is a substring of the prompt, else `default_response`. No network.
  Records calls (model + a redaction-safe marker) for assertions.
- `contracts.py` — `CompletionRequest(model, prompt, temperature=None,
  max_tokens=None)`, `CompletionResponse(model, text, finish_reason=None)`;
  frozen, Pydantic-validated.
- `errors.py` — `LLMGatewayError(message, *, provider_status=None,
  provider_detail=None)` base; `CompletionError(LLMGatewayError)`.
- `README.md` — completion surface, mirroring the M4 gateway README.

Per-call timeout; **no internal retry**; **never logs prompt or response text**.
Merge reconciliation with M4 is limited to `errors.py`, `__init__.py`, and
`pyproject.toml` (additive).

### 2. `packages/ai/` (new package: `jobfitengine_ai`)

- `pyproject.toml` — `jobfitengine_ai`, deps `pydantic` + `pyyaml`.
- `src/jobfitengine_ai/prompts/model.py` — `PromptTemplate(BaseModel, frozen)`:
  `key: str`, `version: int`, `description: str`, `input_vars: tuple[str, ...]`,
  `allowed_outputs: tuple[str, ...] | None`, `refusal_output: str | None`,
  `template: str`. Load-time validator: the set of `{token}` placeholders in
  `template` (grammar `{<word.dotted.path>}`) **equals** `set(input_vars)` — an
  undeclared or unused placeholder is a `ValueError`. `render(values: dict[str,
  str]) -> str` substitutes each placeholder; missing key raises `PromptError`.
- `src/jobfitengine_ai/prompts/registry.py` — `get_prompt(key) -> PromptTemplate`
  resolves `key` to `library/<key>.yaml`, parses + validates + caches
  (`lru_cache`). Unknown key or invalid file → `PromptError`.
- `src/jobfitengine_ai/prompts/library/normalization/work_from_anywhere.yaml` —
  the first prompt (schema above).
- `src/jobfitengine_ai/prompts/__init__.py` — exports `PromptTemplate`,
  `get_prompt`, `PromptError`.
- `README.md` — prompt schema, how to add a prompt, AGENTS.md alignment.

No import of `jobfitengine_normalization`; `render` takes a plain dict.

### 3. `packages/normalization/.../config.py`

`FieldStrategy`: remove `prompt`, add `prompt_key: str | None = None` (see
config contract above). No change to the `ExtractionStrategy` enum (`LLM = "llm"`
stays).

### 4. `packages/normalization/.../normalizers/coerce.py` (new)

Pure, never-raising coercers returning the typed value **or `None`**, enforcing
the contract's bounds so construction of the (validated) `NormalizedJobVersion`
cannot raise:

- `to_clean_str`, `make_enum_coercer(EnumCls)`, `to_int_in_range(lo, hi)`,
  `to_decimal_in_range(lo, hi)`, `to_bool`, `to_str_list`.

`CANONICAL_FIELD_COERCERS: dict[str, Coercer]` for the **new** 1:1 fields:

| field | coercer |
|---|---|
| `language_of_listing` | `to_clean_str` |
| `seniority` | `make_enum_coercer(Seniority)` |
| `work_from_anywhere` | `make_enum_coercer(WfaPolicy)` |
| `wfa_days_per_year` | `to_int_in_range(0, 366)` |
| `timezone_overlap_hours` | `to_int_in_range(0, 24)` |
| `relocation_offered` | `to_bool` |
| `visa_sponsorship` | `make_enum_coercer(VisaSponsorship)` |
| `experience_min_years` | `to_decimal_in_range(0, 80)` |
| `experience_max_years` | `to_decimal_in_range(0, 80)` |
| `education_min` | `make_enum_coercer(EducationLevel)` |
| `skills` | `to_str_list` |

Unknown-enum / out-of-range / unparseable ⇒ `None` (preserves the
NULL-over-`unspecified` convention). Existing bespoke assembly (title, salary
block, `description_markdown`, URLs, dates, `remote_policy`, `employment_type`,
`contract_term`, locations, languages, company) is **left unchanged** —
consolidating it into the registry is a deferred cleanup (keeps regression risk
and golden-test churn low).

### 5. `packages/normalization/.../pipeline.py`

- `_assemble`: after the existing bespoke dict, add a loop —
  `assembled[field] = coerce(extracted.get(field))` for each entry in
  `CANONICAL_FIELD_COERCERS`.
- `run()`: pass the 11 new fields from `assembled` into the
  `NormalizedJobVersion(...)` constructor.
- `__init__`: add optional `completion_client: CompletionClient | None = None`
  and `completion_model: str | None = None`; construct
  `LLMExtractor(completion_client, completion_model)` in the strategies dict.
- Validation: when `extracted[field]` was non-blank but the coerced
  `assembled[field]` is `None`, flip that field's meta to `INVALID` and append an
  `ExtractionError(reason="coercion to <type> failed")`, mirroring the existing
  currency-INVALID path. Generalize the `_CURRENCY_FIELDS` check to cover the
  registry fields.

### 6. `packages/normalization/.../extractors/llm.py` (replace stub)

`LLMExtractor(completion_client: CompletionClient | None = None, model: str |
None = None)`, `name = "llm"`. `extract(spec, ctx)` returns `found=False`
(fall-through, never raises, never logs text) when: no client; no `prompt_key`;
`get_prompt` fails (`PromptError`); a declared `input_var` resolves blank via
`_resolve_path`; no model; the gateway raises `LLMGatewayError`; or the response
is blank. On success: `render` the template with resolved values, call
`complete_text(model=..., prompt=..., timeout_seconds=spec.timeout_seconds)`,
return `found=True, raw_value=text.strip(),
source_path=f"llm:{spec.prompt_key}@v{tmpl.version}"`. Logs `model`,
`prompt_key`, outcome, latency only. `CompletionClient` is a `TYPE_CHECKING`
import; `get_prompt` is a runtime import from `jobfitengine_ai`.

`packages/normalization/pyproject.toml` gains a runtime dep on `jobfitengine_ai`
and a typing dep on `jobfitengine_llm_gateway`.

### 7. `apps/api/app/core/config.py`

Add `litellm_master_key: str | None = None`, `default_chat_model: str =
"ollama/llama3.1"`, `llm_completion_timeout_seconds: float = 30.0`
(`litellm_base_url` already present).

### 8. `apps/api/app/workers/normalization_tasks.py`

At the pipeline construction site (~line 110), build
`LiteLLMCompletionClient(base_url=settings.litellm_base_url,
api_key=settings.litellm_master_key,
timeout_seconds=settings.llm_completion_timeout_seconds)`, pass it plus
`completion_model=settings.default_chat_model` into `NormalizationPipeline(...)`,
and `close()` it in a `finally`.

### 9. `config/` + docs

- `config/portals.example.yml`: add the worked `work_from_anywhere` chain
  (`html_to_text` → `llm` with `prompt_key` → `enum_mapping`) to one portal,
  corrected to `strategy: llm` (and the user example's trailing comma fixed).
- `config/portals-yml-reference.md`: document the `llm` strategy (`prompt_key`
  required, optional `timeout_seconds`, prompt resolved from
  `packages/ai/prompts`, templating via the prompt's `input_vars`).
- `packages/llm_gateway/README.md`, `packages/ai/README.md`,
  `packages/normalization/README.md` (the `llm` strategy is now implemented; the
  newly producible fields; the field-ordering requirement).
- `.env-example`: add `LLM_COMPLETION_TIMEOUT_SECONDS`; note that
  `DEFAULT_CHAT_MODEL` / `LITELLM_MASTER_KEY` feed the completion gateway.
- `docker-compose.*.yml`: no change (litellm + ollama already present). Doc note:
  `ollama pull llama3.1` is required for a local run.

## Data flow (worked example)

```
raw.description_html
  ── html_to_text ──▶ extracted.description_plain
  ── llm (prompt_key: normalization/work_from_anywhere) ──▶ extracted.work_from_anywhere_raw
  ── enum_mapping ──▶ extracted.work_from_anywhere   ("Can not tell" → unmapped → None)
  ── coerce make_enum_coercer(WfaPolicy) ──▶ NormalizedJobVersion.work_from_anywhere
  ── NormalizationService.persist ──▶ job_versions.work_from_anywhere
```

## Error handling / fall-through

| `llm` failure mode | result |
|---|---|
| no client configured | `found=False` (fall through) + error |
| missing `prompt_key` | `found=False` + error |
| unknown `prompt_key` / invalid prompt file | `found=False` + error |
| required `input_var` blank/missing | `found=False` (fall through) |
| gateway / transport / HTTP error (`LLMGatewayError`) | `found=False` (fall through) + error |
| empty / blank model response | `found=False` (fall through) |
| success | `found=True`, `raw_value=text` |

Never raises; never logs prompt or response text.

## Security

- **Never log** prompt or completion text (job descriptions now; resumes later).
  Log `model` / `prompt_key` / outcome / latency only. Key-name redaction is a
  backstop, not a license (AGENTS security conventions).
- `api_key` from `Settings`/env; never logged.
- The worker now calls the internal LiteLLM proxy — an existing Compose service,
  not a new external dependency.

## Testing

- **`llm_gateway`** — fake client returns canned text; `LiteLLMCompletionClient`
  via `httpx.MockTransport`: success, non-200 (asserts `provider_status`),
  non-JSON, missing `choices`, network error → `CompletionError`; `complete_text`
  unwrap; timeout threaded.
- **`ai.prompts`** — `PromptTemplate` validation (placeholder ↔ `input_vars`
  bijection; undeclared and unused placeholders both error); `render` success +
  missing value → `PromptError`; `get_prompt` unknown key → `PromptError`;
  loads + validates `work_from_anywhere.yaml`; cache returns the same object.
- **`coerce`** — each coercer: valid, unknown-enum → `None`, out-of-range →
  `None`, unparseable → `None`; registry covers the expected field set.
- **`llm` extractor** — with `DeterministicFakeCompletionClient`: happy path
  (text + `llm:<key>@v<n>` provenance); no client / missing `prompt_key` / blank
  input var / gateway error / blank response all fall through; `caplog` asserts
  no prompt or response text is logged.
- **pipeline** — e2e with a fake client and a config doing `html_to_text → llm →
  enum_mapping → coercion` produces `work_from_anywhere` on the contract; a bad
  enum response → `None` + `INVALID` meta; existing golden/smoke tests are
  unaffected (no client ⇒ stub-equivalent fall-through).
- **`Settings`** — the new fields parse with correct defaults.
- No real LLMs anywhere (AGENTS testing conventions).

## Trade-offs / accepted consequences

- **Config contract change.** Inline `prompt:` is removed in favor of
  `prompt_key:` and now rejected by `extra="forbid"`. Doc-only impact — the
  inline field was unused stub surface.
- **New normalization dependencies.** `jobfitengine_ai` (runtime, prompts) and
  `jobfitengine_llm_gateway` (typing). Acceptable downward layering.
- **Field-ordering dependency.** An `llm` prompt referencing `extracted.X`
  requires `X` to be produced earlier in the field list. Mitigation: a blank
  placeholder falls through safely (yields no value); documented. No automatic
  dependency sort (YAGNI).
- **Coercion registry scoped to the new fields.** Existing bespoke assembly is
  untouched; consolidation deferred.
- **M4 reconciliation.** `errors.py` / `__init__.py` / `pyproject.toml` overlap
  on merge; additive and trivial.
- **Latency / cost** when `llm` is enabled per field is bounded by the per-call
  timeout + fall-through; not optimized (no batching/caching). Out of scope.

## Phasing / commit order

Small, reviewable commits. Phases 1–3 are independent; phase 4 depends on 1 + 2
and exercises 3.

1. `llm_gateway` completion package + tests.
2. `jobfitengine_ai` prompts package + `work_from_anywhere` prompt + tests.
3. Coercion registry + pipeline field wiring + tests (no LLM dependency; uses
   existing extractors).
4. Real `llm` extractor + `prompt_key` config + `Settings` + worker wiring +
   example portal config + docs + tests.

## Definition of done (AGENTS.md)

- `make test` / `make lint` green.
- Public interfaces documented (gateway, prompts, config contract, `Settings`).
- No DB migration (columns already exist).
- The prompt artifact carries input contract / output schema / refusal condition,
  with parser tests separate from wording.
- Security reviewed: no PII logging.
- `.env-example` updated; AGENTS.md prompt-location honored (no change needed).

## Notes on working-tree state

Branch `feature/M11-implement-llm-extractor` off `master`; clean tree at design
time. No DB migration is part of this change — every target column already
exists from `0002_canonical_schema.py`.
