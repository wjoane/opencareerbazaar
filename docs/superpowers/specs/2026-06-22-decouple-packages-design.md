# Package Decoupling onto `shared` (M14) — Design Spec

**Date:** 2026-06-22
**Status:** Approved
**Branch:** `feature/M14-decouple-packages`

## 1. Context

The pipeline-stage packages import each other directly. Three sibling-edge import
sites exist in package `src/` (verified by direct grep, not the dependency
manifests alone):

| # | Import site | Imports | Edge |
|---|-------------|---------|------|
| E1 | `normalization/transformers/url_normalize.py` | `jobfitengine_ingestion.urls.canonicalize_url` | normalization → ingestion |
| E2 | `normalization/extractors/base.py` | `jobfitengine_ingestion.mapping.extract` | normalization → ingestion |
| E3 | `deduplication/contracts.py` | `jobfitengine_normalization.enums` (10 vocab enums) | deduplication → normalization |

The matching `pyproject.toml` dependencies are `normalization → jobfitengine-ingestion`
and `deduplication → jobfitengine-normalization`. `ingestion` itself is already clean
(no sibling imports).

The three imported pieces are all **pure, stdlib-only** code:

- `ingestion/urls.py` — `urllib`-only URL resolution/canonicalization (85 lines).
- `ingestion/mapping.py` — `re`-only restricted-JSON-path extraction + field mapping (92 lines).
- `normalization/enums.py` — `StrEnum` controlled vocabularies + a few pipeline-internal
  status enums (151 lines).

None of them depends on anything package-specific, so each is a clean relocation.

## 2. Objective

Every pipeline-stage package (`ingestion`, `normalization`, `deduplication`) depends on
**`shared` only** for cross-package logic. Logic needed by more than one package moves
into `shared`. Both sibling edges (E1/E2 normalization→ingestion, E3 deduplication→
normalization) are removed.

**Out of scope / explicitly retained:** `normalization` keeps its dependencies on
`ai` (prompt registry) and `llm_gateway` (completion client). These are foundation/
capability packages, treated like `shared` (and external deps) for the purpose of this
rule — confirmed with the requester. `documents` and `matching` are not yet packaged
(no `pyproject.toml`, not in the dependency graph) and are untouched. `apps/api` is the
composition root and may continue importing every package.

### Target dependency graph

```text
shared        ← (no internal deps)
ai            ← (foundation capability, allowed)
llm_gateway   ← (foundation capability, allowed)
ingestion     → shared
normalization → shared, ai, llm_gateway
deduplication → shared
apps/api      → everything   (composition root, exempt)
```

## 3. Decisions Log

| # | Decision | Rationale |
|---|----------|-----------|
| D1 | **`ai` and `llm_gateway` stay as `normalization` deps**, not folded into `shared`. | Requester confirmed. Folding the LLM client into `shared` would pull `httpx` + prompt YAML assets into the foundation and make `ingestion` transitively depend on the gateway, contradicting AGENTS.md (gateway as a standalone abstraction; prompts in `packages/ai/prompts`). |
| D2 | **Relocate `urls.py` and `mapping.py` verbatim** to `jobfitengine_shared.urls` / `jobfitengine_shared.mapping`. | Both are pure stdlib utilities mis-filed under `ingestion`; they match `shared`'s "stdlib-only utility submodule" pattern (`text`, `fuzzy`). No behavior change. |
| D3 | **Split `enums.py` by responsibility.** Canonical *domain vocabulary* moves to `jobfitengine_shared.enums`; *pipeline-internal* status enums stay in `normalization.enums`. | Keeps `shared` as the canonical job-domain vocabulary and avoids leaking normalization's internal state machine into the foundation. Domain enums describe the job/company; pipeline enums describe how normalization ran. |
| D4 | **Domain enums** (to `shared`): `JobStatus, EmploymentType, ContractTerm, Seniority, RemotePolicy, WfaPolicy, VisaSponsorship, SalaryPeriod, EducationLevel, CefrLevel, LanguageRequirement, CompanySize, CompanyType`. **Pipeline enums** (stay in `normalization`): `NormalizationStatus, ExtractionStrategy, ValidationStatus`. | The 10 enums `deduplication` imports are all in the domain set. The three retained enums are imported only inside `normalization`. `JobStatus`/`CompanySize`/`CompanyType` are domain vocabulary even though only `normalization` consumes them today. |
| D5 | **Clean break — no re-export shims.** Every importer is updated to the new path; old modules/symbols are deleted. | A `from jobfitengine_shared.* import *` shim would leave two import paths for one definition — the kind of cruft AGENTS.md says to avoid. The change is mechanical and `make test` verifies it. |
| D6 | **`shared.__init__` stays empty**; new modules are imported directly (`import jobfitengine_shared.enums`). | Preserves the existing "importing a submodule pulls in only that submodule's deps" property. All three new modules are stdlib-only, so they add no dependency weight to `shared`. |
| D7 | **`pyproject.toml` edits:** drop `jobfitengine-ingestion` from `normalization`; drop `jobfitengine-normalization` from `deduplication`. `normalization` keeps `shared[fuzzy]`, `ai`, `llm_gateway`; `deduplication` keeps `shared[fuzzy]`. | Make the manifests match the new import graph; an unused declared dep is misleading. |
| D8 | **Tests move with their code:** `ingestion` URL/mapping tests → `packages/shared/tests/`; `normalization`'s enum tests split so domain-enum tests land in `shared`. | Tests live beside the code they exercise; `shared` must independently cover what it now owns. |

## 4. Concrete Changes

### 4.1 New `shared` modules

- `packages/shared/src/jobfitengine_shared/urls.py` — moved verbatim from
  `ingestion/urls.py` (`resolve_url`, `canonicalize_url`, `_is_tracking_param`,
  `TRACKING_PARAM_PREFIXES`, `TRACKING_PARAM_NAMES`).
- `packages/shared/src/jobfitengine_shared/mapping.py` — moved verbatim from
  `ingestion/mapping.py` (`extract`, `apply_field_map`, `_tokenize`, `_TOKEN_RE`,
  `FieldSpec`).
- `packages/shared/src/jobfitengine_shared/enums.py` — the 13 domain vocabulary enums
  from D4, moved verbatim (same names, same members).

### 4.2 Deleted from origin packages

- `ingestion/urls.py`, `ingestion/mapping.py` (whole modules).
- The 13 domain enums removed from `normalization/enums.py`; the module retains only
  `NormalizationStatus`, `ExtractionStrategy`, `ValidationStatus`.

### 4.3 Call-site updates (import-path swaps only)

- **`urls`** (3 files): `ingestion/discovery/service.py`, `ingestion/tests/test_url_canonicalization.py`,
  `normalization/transformers/url_normalize.py` → import from `jobfitengine_shared.urls`.
- **`mapping`** (6 files): `ingestion/discovery/service.py`, `ingestion/scrapers/json_api.py`,
  `ingestion/scrapers/parts.py`, `ingestion/scrapers/html.py`, `ingestion/tests/test_mapping.py`,
  `normalization/extractors/base.py` → import from `jobfitengine_shared.mapping`. (Doc-comment
  references in `ingestion/dom_values.py` and `ingestion/scrapers/html.py` updated to the new
  module path.)
- **`enums`** (~24 files across `normalization`, `deduplication`, `apps/api`, `tests/`): each
  importer of a *domain* enum switches `jobfitengine_normalization.enums` →
  `jobfitengine_shared.enums`. Importers of a *pipeline* enum keep
  `jobfitengine_normalization.enums`. Files importing both split the import line.

### 4.4 Packaging & docs

- `pyproject.toml`: D7 edits.
- READMEs updated: `shared` (now owns URL/mapping utils + domain enums), `ingestion`
  (no longer owns URL/mapping), `normalization` (enums split; no ingestion dep),
  `deduplication` (depends on `shared`, not `normalization`).
- `TREE.md` regenerated for the moved files.
- No Alembic migration (enum *values* unchanged; only the Python import path moves —
  the DB columns in `apps/api/app/models/*` bind to the same enum members).
- No `.env`/`docker-compose`/prompt-contract changes.

## 5. Testing

- `make test` is the gate. After the moves, the full suite must pass unchanged in
  behavior (pure relocations + import-path swaps).
- `packages/shared/tests/` gains the relocated `test_url_canonicalization.py` and
  `test_mapping.py`, plus the domain-enum portion of the former
  `normalization/tests/test_enums.py`.
- `normalization/tests/test_enums.py` retains coverage for the three pipeline enums.
- A guard check (grep or import-linter, decided in the plan) asserts no
  `packages/{ingestion,normalization,deduplication}/src` file imports a *sibling*
  pipeline package — the regression that keeps the decoupling from silently returning.

## 6. Risks & Mitigations

- **Missed call site → ImportError.** Mitigated by `make test` (the moved symbols are
  broadly exercised) and the D5 clean break (a stale path fails loudly rather than
  resolving through a shim).
- **Enum identity in the DB layer.** `apps/api` ORM models bind columns to these enum
  classes; because members and values are byte-identical after the move, no migration
  is required. Verified against `apps/api/app/models/canonical.py` and `cluster.py`.
- **Circular import via `shared`.** None introduced: all three new modules are
  stdlib-only and `shared.__init__` stays empty.

## 7. Definition of Done

- No `packages/{ingestion,normalization,deduplication}/src` module imports a sibling
  pipeline package; the guard check passes.
- `pyproject.toml` manifests list only `shared` (+ `ai`/`llm_gateway` for normalization)
  as internal deps.
- `make test` and `make lint` pass.
- READMEs and `TREE.md` updated in the same change.
