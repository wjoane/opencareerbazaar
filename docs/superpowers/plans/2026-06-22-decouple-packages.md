# Package Decoupling onto `shared` (M14) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the two sibling cross-dependencies between the pipeline-stage packages (`normalization → ingestion`, `deduplication → normalization`) by relocating pure utilities and the canonical job-domain enum vocabulary into `shared`.

**Architecture:** Move `ingestion/urls.py` and `ingestion/mapping.py` verbatim into `shared` (pure stdlib utilities). Split `normalization/enums.py`: the canonical job-domain vocabulary moves to `jobfitengine_shared.enums`; three pipeline-internal status enums stay in `normalization`. Every importer is updated to the new path (clean break, no re-export shims). A final AST guard test locks in the invariant.

**Tech Stack:** Python 3.12, setuptools editable installs, pytest, ruff/mypy/pylint/vulture, Docker Compose dev stack.

## Global Constraints

- Python ≥ 3.12. No new runtime dependencies (all moved code is stdlib-only).
- Tests and lint run **inside the dev Docker stack**. Bring it up once before starting: `make dev-up`. Per-package gates: `make test-shared`, `make test-ingestion`, `make test-normalization`, `make test-deduplication`, `make test-api`; lint: `make lint-<pkg>`. Full gate: `make test` and `make lint`.
- Packages are editable-installed (`pip install -e`) and `./packages` is volume-mounted, so moved/new modules are importable live — no image rebuild needed. (If a new module is somehow not found, `make dev-build` rebuilds the `api` image.)
- **Dependency rule:** `ingestion`, `normalization`, `deduplication` may import, among the in-repo packages, only `shared` from each other's set; `normalization` may additionally import `ai` and `llm_gateway`. `apps/api` is the composition root and is exempt. Because all packages are co-installed in one container, a leftover sibling import keeps working at runtime — the **AST guard test (Task 4) is the real enforcement**; deleting the moved symbols is the secondary safety net.
- **Clean break:** no `from jobfitengine_shared.* import *` re-export shims. Update every importer.
- **DOMAIN enums** (13) → `jobfitengine_shared.enums`: `JobStatus, EmploymentType, ContractTerm, Seniority, RemotePolicy, WfaPolicy, VisaSponsorship, SalaryPeriod, EducationLevel, CefrLevel, LanguageRequirement, CompanySize, CompanyType`.
- **PIPELINE enums** (3) stay in `jobfitengine_normalization.enums`: `NormalizationStatus, ExtractionStrategy, ValidationStatus`.
- Branch: `feature/M14-decouple-packages` (already created). Commit trailer on every commit:
  `Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>`

---

## File Structure

**Created:**
- `packages/shared/src/jobfitengine_shared/urls.py` (moved verbatim from ingestion)
- `packages/shared/src/jobfitengine_shared/mapping.py` (moved verbatim from ingestion)
- `packages/shared/src/jobfitengine_shared/enums.py` (13 domain enums)
- `packages/shared/tests/test_url_canonicalization.py` (moved)
- `packages/shared/tests/test_mapping.py` (moved)
- `packages/shared/tests/test_enums.py` (domain-enum subset, split out)
- `apps/api/tests/test_package_decoupling.py` (AST guard)

**Deleted:**
- `packages/ingestion/src/jobfitengine_ingestion/urls.py`
- `packages/ingestion/src/jobfitengine_ingestion/mapping.py`
- `packages/ingestion/tests/test_url_canonicalization.py`
- `packages/ingestion/tests/test_mapping.py`

**Modified:** `normalization/enums.py` (trimmed to 3 pipeline enums) + ~24 importer files + 2 `pyproject.toml` + 4 READMEs + `TREE.md`.

---

## Task 1: Relocate URL utilities to `shared`

**Files:**
- Move: `packages/ingestion/src/jobfitengine_ingestion/urls.py` → `packages/shared/src/jobfitengine_shared/urls.py`
- Move: `packages/ingestion/tests/test_url_canonicalization.py` → `packages/shared/tests/test_url_canonicalization.py`
- Modify: `packages/ingestion/src/jobfitengine_ingestion/discovery/service.py:26`
- Modify: `packages/normalization/src/jobfitengine_normalization/transformers/url_normalize.py:17`
- Modify: `packages/shared/README.md`, `packages/ingestion/README.md`

**Interfaces:**
- Produces: `jobfitengine_shared.urls.canonicalize_url(listing_url, *, source_page_url=None, base_url="") -> str` and `resolve_url(listing_url, *, source_page_url, base_url) -> str` (signatures unchanged from the ingestion originals).

- [ ] **Step 1: Move the test, point it at the new module**

```bash
git mv packages/ingestion/tests/test_url_canonicalization.py packages/shared/tests/test_url_canonicalization.py
```

Then edit line 1 of the moved file:

```python
# from:
from jobfitengine_ingestion.urls import canonicalize_url, resolve_url
# to:
from jobfitengine_shared.urls import canonicalize_url, resolve_url
```

- [ ] **Step 2: Run the shared tests to verify the new path fails**

Run: `make test-shared`
Expected: FAIL — `ModuleNotFoundError: No module named 'jobfitengine_shared.urls'`

- [ ] **Step 3: Move the module verbatim**

```bash
git mv packages/ingestion/src/jobfitengine_ingestion/urls.py packages/shared/src/jobfitengine_shared/urls.py
```

The file has no internal dependencies (stdlib `urllib` only), so it moves with **no content changes**.

- [ ] **Step 4: Run the shared tests to verify they pass**

Run: `make test-shared`
Expected: PASS

- [ ] **Step 5: Update the two remaining importers**

In `packages/ingestion/src/jobfitengine_ingestion/discovery/service.py` (line 26):

```python
# from:
from jobfitengine_ingestion.urls import canonicalize_url
# to:
from jobfitengine_shared.urls import canonicalize_url
```

In `packages/normalization/src/jobfitengine_normalization/transformers/url_normalize.py` (line 17):

```python
# from:
from jobfitengine_ingestion.urls import canonicalize_url
# to:
from jobfitengine_shared.urls import canonicalize_url
```

- [ ] **Step 6: Run the affected package suites**

Run: `make test-ingestion && make test-normalization`
Expected: PASS for both (ingestion no longer defines `urls`; both now resolve it from `shared`)

- [ ] **Step 7: Update READMEs**

In `packages/shared/README.md`, add a bullet to its module list:
`- \`jobfitengine_shared.urls\` — URL resolution and canonicalization (stdlib-only; moved from ingestion in M14).`

In `packages/ingestion/README.md`, remove any sentence/bullet describing `urls.py` / URL canonicalization as living in ingestion (search the file for "canonical" / "urls"). If it documents the function, change the reference to `jobfitengine_shared.urls`.

- [ ] **Step 8: Lint**

Run: `make lint-shared && make lint-ingestion && make lint-normalization`
Expected: PASS (ruff, mypy, pylint, vulture all clean)

- [ ] **Step 9: Commit**

```bash
git add -A
git commit -m "M14: relocate URL utilities to shared

Move urls.py (canonicalize_url/resolve_url) verbatim from ingestion to
jobfitengine_shared.urls; update ingestion + normalization importers and the
test. Pure stdlib relocation, no behavior change.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 2: Relocate mapping utilities to `shared` and drop the normalization→ingestion dep

**Files:**
- Move: `packages/ingestion/src/jobfitengine_ingestion/mapping.py` → `packages/shared/src/jobfitengine_shared/mapping.py`
- Move: `packages/ingestion/tests/test_mapping.py` → `packages/shared/tests/test_mapping.py`
- Modify: `packages/ingestion/src/jobfitengine_ingestion/discovery/service.py:24`
- Modify: `packages/ingestion/src/jobfitengine_ingestion/scrapers/json_api.py:21`
- Modify: `packages/ingestion/src/jobfitengine_ingestion/scrapers/parts.py:22`
- Modify: `packages/ingestion/src/jobfitengine_ingestion/scrapers/html.py:35` (import) and `:17` (docstring reference)
- Modify: `packages/ingestion/src/jobfitengine_ingestion/dom_values.py:3` (docstring reference)
- Modify: `packages/normalization/src/jobfitengine_normalization/extractors/base.py:14`
- Modify: `packages/normalization/pyproject.toml` (drop `jobfitengine-ingestion`)
- Modify: `packages/shared/README.md`, `packages/ingestion/README.md`, `packages/normalization/README.md`

**Interfaces:**
- Produces: `jobfitengine_shared.mapping.extract(value, path) -> Any`, `jobfitengine_shared.mapping.apply_field_map(source, field_map) -> tuple[dict, dict[str,str], bool]`, and `FieldSpec = str | dict[str, Any]` (unchanged from the ingestion originals).

- [ ] **Step 1: Move the test, point it at the new module**

```bash
git mv packages/ingestion/tests/test_mapping.py packages/shared/tests/test_mapping.py
```

Edit line 3 of the moved file:

```python
# from:
from jobfitengine_ingestion.mapping import apply_field_map, extract
# to:
from jobfitengine_shared.mapping import apply_field_map, extract
```

- [ ] **Step 2: Run shared tests to verify the new path fails**

Run: `make test-shared`
Expected: FAIL — `ModuleNotFoundError: No module named 'jobfitengine_shared.mapping'`

- [ ] **Step 3: Move the module verbatim**

```bash
git mv packages/ingestion/src/jobfitengine_ingestion/mapping.py packages/shared/src/jobfitengine_shared/mapping.py
```

Stdlib `re` only — no content changes.

- [ ] **Step 4: Run shared tests to verify they pass**

Run: `make test-shared`
Expected: PASS

- [ ] **Step 5: Update the five importers**

Apply the same replacement `jobfitengine_ingestion.mapping` → `jobfitengine_shared.mapping` (symbol lists unchanged) in:

- `ingestion/.../discovery/service.py:24` — `from jobfitengine_shared.mapping import extract`
- `ingestion/.../scrapers/json_api.py:21` — `from jobfitengine_shared.mapping import apply_field_map, extract`
- `ingestion/.../scrapers/parts.py:22` — `from jobfitengine_shared.mapping import apply_field_map, extract`
- `ingestion/.../scrapers/html.py:35` — `from jobfitengine_shared.mapping import extract`
- `normalization/.../extractors/base.py:14` — `from jobfitengine_shared.mapping import extract as _ingestion_extract` (keep the alias; renaming it is out of scope)

Also fix the two docstring references (they name the old module path):
- `ingestion/.../scrapers/html.py:17` — change `jobfitengine_ingestion.mapping` to `jobfitengine_shared.mapping`
- `ingestion/.../dom_values.py:3` — change `jobfitengine_ingestion.mapping` to `jobfitengine_shared.mapping`

- [ ] **Step 6: Run ingestion + normalization suites**

Run: `make test-ingestion && make test-normalization`
Expected: PASS for both

- [ ] **Step 7: Drop the now-unused dependency from normalization**

In `packages/normalization/pyproject.toml`, remove the `"jobfitengine-ingestion",` line from `dependencies`. The block becomes (other deps unchanged):

```toml
dependencies = [
  "pydantic>=2.8.0",
  "PyYAML>=6.0.0",
  "beautifulsoup4>=4.12.0",
  "lxml>=5.2.0",
  "markdownify>=0.13.1",
  "bleach>=6.1.0",
  "python-dateutil>=2.9.0",
  "pycountry>=24.6.1",
  "jobfitengine-shared[fuzzy]",
  "jobfitengine-ai",
  "jobfitengine-llm-gateway",
]
```

- [ ] **Step 8: Update READMEs**

- `packages/shared/README.md`: add `- \`jobfitengine_shared.mapping\` — restricted JSON-path extraction and field-map application (stdlib-only; moved from ingestion in M14).`
- `packages/ingestion/README.md`: remove the `mapping.py` description (or repoint it to `jobfitengine_shared.mapping`).
- `packages/normalization/README.md`: if it lists `jobfitengine-ingestion` as a dependency, remove that; state it depends on `shared`, `ai`, `llm_gateway`.

- [ ] **Step 9: Lint**

Run: `make lint-shared && make lint-ingestion && make lint-normalization`
Expected: PASS

- [ ] **Step 10: Commit**

```bash
git add -A
git commit -m "M14: relocate mapping utilities to shared; drop normalization->ingestion dep

Move mapping.py (extract/apply_field_map) verbatim from ingestion to
jobfitengine_shared.mapping; update ingestion + normalization importers, fix
docstring references, and remove jobfitengine-ingestion from normalization's
dependencies. normalization no longer imports any ingestion module.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 3: Split domain enums into `shared.enums` and drop the deduplication→normalization dep

This is the wide, mechanical task. Create the new shared module, trim the normalization module, then update every domain-enum importer. Pipeline-enum-only importers (`NormalizationStatus` / `ExtractionStrategy` / `ValidationStatus`) are **left unchanged**.

**Files:**
- Create: `packages/shared/src/jobfitengine_shared/enums.py`
- Modify (replace): `packages/normalization/src/jobfitengine_normalization/enums.py`
- Modify: normalization src — `normalizers/coerce.py`, `normalizers/salary.py`, `normalizers/language.py`, `pipeline.py`, `contracts.py`
- Modify: deduplication src — `contracts.py`
- Modify: apps/api src — `app/schemas/clusters.py`, `app/services/clusters/service.py`, `app/models/canonical.py`, `app/models/cluster.py`
- Move/split test: `packages/normalization/tests/test_enums.py` → also create `packages/shared/tests/test_enums.py`
- Modify tests — normalization: `test_normalizer_language.py`, `test_pipeline_smoke.py`, `test_coerce.py`, `test_pipeline_llm_e2e.py`, `test_normalizer_salary.py`, `test_pipeline_field_wiring.py`, `test_contracts.py`; deduplication: `test_merge_recency_fill.py`, `test_contracts.py`; apps/api: `test_cluster_api.py`, `test_search_frontend_backend.py`
- Modify: `packages/deduplication/pyproject.toml` (drop `jobfitengine-normalization`)
- Modify: `packages/shared/README.md`, `packages/normalization/README.md`, `packages/deduplication/README.md`

**Interfaces:**
- Produces: `jobfitengine_shared.enums` exporting the 13 domain `StrEnum` classes named in Global Constraints, with identical members/values to the originals.
- `jobfitengine_normalization.enums` retains exactly `NormalizationStatus`, `ExtractionStrategy`, `ValidationStatus`.

- [ ] **Step 1: Create `packages/shared/src/jobfitengine_shared/enums.py`**

```python
"""Canonical job-domain enum vocabulary, shared across jobfitengine packages.

StrEnum mirrors of the Postgres native ENUM types used by the canonical
schema. Single source of truth for valid values: the normalization Pydantic
contracts, the deduplication contracts, the SQLAlchemy ``Enum`` column
definitions (``apps/api/app/models/canonical.py``), and Alembic migrations
must all import from here.

NULL is the only "unknown / missing" value - no enum carries an
``unspecified`` sentinel.
"""

from __future__ import annotations

from enum import StrEnum


class JobStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    POSSIBLY_INACTIVE = "possibly_inactive"
    INACTIVE = "inactive"
    CLOSED = "closed"


class EmploymentType(StrEnum):
    FULL_TIME = "full_time"
    PART_TIME = "part_time"
    CONTRACT = "contract"
    INTERNSHIP = "internship"
    TEMPORARY = "temporary"
    FREELANCE = "freelance"
    VOLUNTEER = "volunteer"


class ContractTerm(StrEnum):
    PERMANENT = "permanent"
    FIXED_TERM = "fixed_term"
    TEMPORARY = "temporary"
    SEASONAL = "seasonal"
    APPRENTICESHIP = "apprenticeship"


class Seniority(StrEnum):
    INTERN = "intern"
    JUNIOR = "junior"
    MID = "mid"
    SENIOR = "senior"
    LEAD = "lead"
    PRINCIPAL = "principal"
    STAFF = "staff"
    DIRECTOR = "director"
    EXECUTIVE = "executive"


class RemotePolicy(StrEnum):
    REMOTE = "remote"
    HYBRID = "hybrid"
    ONSITE = "onsite"


class WfaPolicy(StrEnum):
    NONE = "none"
    UNLIMITED = "unlimited"
    CAPPED = "capped"


class VisaSponsorship(StrEnum):
    OFFERED = "offered"
    NOT_OFFERED = "not_offered"
    CASE_BY_CASE = "case_by_case"


class SalaryPeriod(StrEnum):
    YEARLY = "yearly"
    MONTHLY = "monthly"
    WEEKLY = "weekly"
    DAILY = "daily"
    HOURLY = "hourly"
    ONE_TIME = "one_time"


class EducationLevel(StrEnum):
    NONE = "none"
    HIGH_SCHOOL = "high_school"
    ASSOCIATE = "associate"
    BACHELOR = "bachelor"
    MASTER = "master"
    PHD = "phd"


class CefrLevel(StrEnum):
    A1 = "a1"
    A2 = "a2"
    B1 = "b1"
    B2 = "b2"
    C1 = "c1"
    C2 = "c2"
    NATIVE = "native"


class LanguageRequirement(StrEnum):
    REQUIRED = "required"
    PREFERRED = "preferred"
    NICE_TO_HAVE = "nice_to_have"


class CompanySize(StrEnum):
    XS = "1-10"
    S = "11-50"
    M = "51-200"
    L = "201-500"
    XL = "501-1000"
    XXL = "1001-5000"
    XXXL = "5001+"


class CompanyType(StrEnum):
    STARTUP = "startup"
    SCALEUP = "scaleup"
    ENTERPRISE = "enterprise"
    AGENCY = "agency"
    NON_PROFIT = "non_profit"
    GOVERNMENT = "government"
    EDUCATIONAL = "educational"
```

- [ ] **Step 2: Replace `packages/normalization/src/jobfitengine_normalization/enums.py` with the trimmed pipeline-only module**

```python
"""Normalization pipeline state enums.

These describe how the normalization pipeline ran, not the canonical job
domain. The canonical job-domain vocabulary lives in
``jobfitengine_shared.enums``.

NULL is the only "unknown / missing" value - no enum carries an
``unspecified`` sentinel.
"""

from __future__ import annotations

from enum import StrEnum


class NormalizationStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


class ExtractionStrategy(StrEnum):
    JSONPATH = "jsonpath"
    JMESPATH = "jmespath"
    HTML_TO_MARKDOWN = "html_to_markdown"
    HTML_TO_TEXT = "html_to_text"
    REGEX = "regex"
    CSS_SELECTOR = "css_selector"
    XPATH = "xpath"
    ENUM_MAPPING = "enum_mapping"
    HEURISTIC = "heuristic"
    LLM = "llm"
    LITERAL = "literal"


class ValidationStatus(StrEnum):
    VALID = "valid"
    INVALID = "invalid"
    MISSING = "missing"
    SKIPPED = "skipped"
```

- [ ] **Step 3: Update normalization src — pure-domain relative imports**

`normalizers/coerce.py:15`:
```python
# from:  from ..enums import EducationLevel, Seniority, VisaSponsorship, WfaPolicy
from jobfitengine_shared.enums import EducationLevel, Seniority, VisaSponsorship, WfaPolicy
```
`normalizers/salary.py:23`:
```python
# from:  from ..enums import SalaryPeriod
from jobfitengine_shared.enums import SalaryPeriod
```
`normalizers/language.py:17`:
```python
# from:  from ..enums import CefrLevel, LanguageRequirement
from jobfitengine_shared.enums import CefrLevel, LanguageRequirement
```
`config.py:17`: **leave unchanged** — `from .enums import ExtractionStrategy` (pipeline enum).

- [ ] **Step 4: Update normalization src — mixed imports (split the line)**

`pipeline.py` — replace the block at lines 19-25:
```python
# from:
from .enums import (
    ContractTerm,
    EmploymentType,
    NormalizationStatus,
    RemotePolicy,
    ValidationStatus,
)
# to:
from jobfitengine_shared.enums import ContractTerm, EmploymentType, RemotePolicy
from .enums import NormalizationStatus, ValidationStatus
```

`contracts.py` — replace the block at lines 16-31:
```python
# from:
from .enums import (
    CefrLevel,
    CompanySize,
    CompanyType,
    ContractTerm,
    EducationLevel,
    EmploymentType,
    JobStatus,
    LanguageRequirement,
    NormalizationStatus,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
    VisaSponsorship,
    WfaPolicy,
)
# to:
from jobfitengine_shared.enums import (
    CefrLevel,
    CompanySize,
    CompanyType,
    ContractTerm,
    EducationLevel,
    EmploymentType,
    JobStatus,
    LanguageRequirement,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
    VisaSponsorship,
    WfaPolicy,
)
from .enums import NormalizationStatus
```

- [ ] **Step 5: Update deduplication src — the violating edge**

`packages/deduplication/src/jobfitengine_deduplication/contracts.py:19-30` — change only the module path; the 10 names and parentheses stay identical:
```python
# from:  from jobfitengine_normalization.enums import (
from jobfitengine_shared.enums import (
    CefrLevel,
    ContractTerm,
    EducationLevel,
    EmploymentType,
    LanguageRequirement,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
    VisaSponsorship,
    WfaPolicy,
)
```
(The `from .enums import MatchReason` line directly below stays unchanged — that's dedup's own enums.)

- [ ] **Step 6: Update apps/api src**

`app/schemas/clusters.py:11` block (10 domain names): change `from jobfitengine_normalization.enums import (` → `from jobfitengine_shared.enums import (`; names unchanged.

`app/services/clusters/service.py:29`:
```python
# from:  from jobfitengine_normalization.enums import EducationLevel
from jobfitengine_shared.enums import EducationLevel
```

`app/models/cluster.py:39` block (10 domain names): change module path to `from jobfitengine_shared.enums import (`; names unchanged.

`app/models/canonical.py:38-53` — **mixed**, split the line:
```python
# from:
from jobfitengine_normalization.enums import (
    CefrLevel,
    CompanySize,
    CompanyType,
    ContractTerm,
    EducationLevel,
    EmploymentType,
    JobStatus,
    LanguageRequirement,
    NormalizationStatus,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
    VisaSponsorship,
    WfaPolicy,
)
# to:
from jobfitengine_shared.enums import (
    CefrLevel,
    CompanySize,
    CompanyType,
    ContractTerm,
    EducationLevel,
    EmploymentType,
    JobStatus,
    LanguageRequirement,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
    VisaSponsorship,
    WfaPolicy,
)
from jobfitengine_normalization.enums import NormalizationStatus
```

`app/services/deduplication/matchers.py:31` and `app/services/deduplication/service.py:31`: **leave unchanged** (`NormalizationStatus` only).

- [ ] **Step 7: Update normalization tests — pure-domain swaps**

Change `from jobfitengine_normalization.enums import` → `from jobfitengine_shared.enums import` (names unchanged) in:
- `tests/test_normalizer_language.py:3` (`CefrLevel, LanguageRequirement`)
- `tests/test_pipeline_smoke.py:12` (`EmploymentType`)
- `tests/test_coerce.py:3` (`EducationLevel, Seniority, WfaPolicy`)
- `tests/test_pipeline_llm_e2e.py:4` (`WfaPolicy`)
- `tests/test_normalizer_salary.py:5` (`SalaryPeriod`)

- [ ] **Step 8: Update normalization tests — mixed/module-style**

`tests/test_pipeline_field_wiring.py:4` — split:
```python
# from:  from jobfitengine_normalization.enums import Seniority, ValidationStatus, WfaPolicy
from jobfitengine_shared.enums import Seniority, WfaPolicy
from jobfitengine_normalization.enums import ValidationStatus
```

`tests/test_contracts.py` — it uses module-style access (`from jobfitengine_normalization import contracts, enums`, then `enums.NormalizationStatus`, `enums.CefrLevel`, `enums.LanguageRequirement`). Add a shared alias and repoint the two domain references:
```python
# line 10, from:
from jobfitengine_normalization import contracts, enums
# to:
from jobfitengine_normalization import contracts, enums
from jobfitengine_shared import enums as shared_enums
```
Then change the domain references (lines 58, 59, 63):
```python
# enums.CefrLevel.C1            -> shared_enums.CefrLevel.C1   (lines 58, 63)
# enums.LanguageRequirement...  -> shared_enums.LanguageRequirement.PREFERRED  (line 59)
```
Leave `enums.NormalizationStatus.COMPLETED` (lines 20, 40, 71) pointing at `enums` (normalization).

- [ ] **Step 9: Split the enum value-set test**

Create `packages/shared/tests/test_enums.py` covering the 13 domain enums:

```python
"""Value-set and sentinel tests for the canonical job-domain enums."""

from __future__ import annotations

import pytest

from jobfitengine_shared import enums

DOMAIN_ENUMS = [
    enums.JobStatus,
    enums.EmploymentType,
    enums.ContractTerm,
    enums.Seniority,
    enums.RemotePolicy,
    enums.WfaPolicy,
    enums.VisaSponsorship,
    enums.SalaryPeriod,
    enums.EducationLevel,
    enums.CefrLevel,
    enums.LanguageRequirement,
    enums.CompanySize,
    enums.CompanyType,
]


@pytest.mark.parametrize(
    ("enum_cls", "expected_values"),
    [
        (enums.JobStatus, {"draft", "active", "possibly_inactive", "inactive", "closed"}),
        (enums.EmploymentType, {"full_time", "part_time", "contract", "internship",
                                "temporary", "freelance", "volunteer"}),
        (enums.ContractTerm, {"permanent", "fixed_term", "temporary", "seasonal",
                              "apprenticeship"}),
        (enums.Seniority, {"intern", "junior", "mid", "senior", "lead", "principal",
                           "staff", "director", "executive"}),
        (enums.RemotePolicy, {"remote", "hybrid", "onsite"}),
        (enums.WfaPolicy, {"none", "unlimited", "capped"}),
        (enums.VisaSponsorship, {"offered", "not_offered", "case_by_case"}),
        (enums.SalaryPeriod, {"yearly", "monthly", "weekly", "daily", "hourly", "one_time"}),
        (enums.EducationLevel, {"none", "high_school", "associate", "bachelor",
                                "master", "phd"}),
        (enums.CefrLevel, {"a1", "a2", "b1", "b2", "c1", "c2", "native"}),
        (enums.LanguageRequirement, {"required", "preferred", "nice_to_have"}),
        (enums.CompanySize, {"1-10", "11-50", "51-200", "201-500", "501-1000",
                             "1001-5000", "5001+"}),
        (enums.CompanyType, {"startup", "scaleup", "enterprise", "agency", "non_profit",
                             "government", "educational"}),
    ],
)
def test_enum_values(enum_cls: type, expected_values: set[str]) -> None:
    assert {member.value for member in enum_cls} == expected_values


@pytest.mark.parametrize("enum_cls", DOMAIN_ENUMS)
def test_no_unspecified_sentinel(enum_cls: type) -> None:
    forbidden = {"unspecified", "unknown"}
    assert not {m.value for m in enum_cls} & forbidden, (
        f"{enum_cls.__name__} must not contain a sentinel value; use NULL instead"
    )
```

(Note: this adds `WfaPolicy` to the sentinel sweep, which the original list omitted — a pre-existing gap closed per AGENTS.md.)

Then reduce `packages/normalization/tests/test_enums.py` to the 3 pipeline enums:

```python
"""Value-set and sentinel tests for the normalization pipeline enums."""

from __future__ import annotations

import pytest

from jobfitengine_normalization import enums

PIPELINE_ENUMS = [
    enums.NormalizationStatus,
    enums.ExtractionStrategy,
    enums.ValidationStatus,
]


@pytest.mark.parametrize(
    ("enum_cls", "expected_values"),
    [
        (enums.NormalizationStatus, {"pending", "completed", "failed"}),
        (enums.ExtractionStrategy, {"jsonpath", "jmespath", "html_to_markdown",
                                    "html_to_text", "regex", "css_selector", "xpath",
                                    "enum_mapping", "heuristic", "llm", "literal"}),
        (enums.ValidationStatus, {"valid", "invalid", "missing", "skipped"}),
    ],
)
def test_enum_values(enum_cls: type, expected_values: set[str]) -> None:
    assert {member.value for member in enum_cls} == expected_values


@pytest.mark.parametrize("enum_cls", PIPELINE_ENUMS)
def test_no_unspecified_sentinel(enum_cls: type) -> None:
    forbidden = {"unspecified", "unknown"}
    assert not {m.value for m in enum_cls} & forbidden, (
        f"{enum_cls.__name__} must not contain a sentinel value; use NULL instead"
    )


def test_html_to_text_strategy_present() -> None:
    from jobfitengine_normalization.enums import ExtractionStrategy

    assert ExtractionStrategy.HTML_TO_TEXT.value == "html_to_text"
```

- [ ] **Step 10: Update deduplication tests — pure-domain swaps**

Change module path to `jobfitengine_shared.enums` (names unchanged) in:
- `packages/deduplication/tests/test_merge_recency_fill.py:18` (`CefrLevel, EmploymentType, LanguageRequirement, RemotePolicy`)
- `packages/deduplication/tests/test_contracts.py:20` (`CefrLevel, EmploymentType, LanguageRequirement, RemotePolicy, SalaryPeriod`)

- [ ] **Step 11: Update apps/api tests — pure-domain swaps**

`apps/api/tests/test_cluster_api.py` — two sites, both pure domain → `jobfitengine_shared.enums`:
- line 24 block (`EducationLevel, EmploymentType, JobStatus, RemotePolicy, SalaryPeriod, Seniority`)
- line 577 (`LanguageRequirement`)

`apps/api/tests/test_search_frontend_backend.py` — four sites, all pure domain → `jobfitengine_shared.enums`:
- line 14 (`EmploymentType, Seniority`), line 160 (`EducationLevel`), line 303 (`SalaryPeriod`), line 318 (`SalaryPeriod`)

`apps/api/tests/test_dedup_engineered_fixtures.py`, `test_normalization_service.py`, `test_dedup_demo_script.py`, `test_dedup_tasks.py`: **leave unchanged** (`NormalizationStatus` only). `tests/integration/test_dedup_e2e.py` and `test_demo_flow_e2e.py`: **leave unchanged** (`NormalizationStatus` only).

- [ ] **Step 12: Drop the now-unused dependency from deduplication**

In `packages/deduplication/pyproject.toml`, remove the `"jobfitengine-normalization",` line. The block becomes:
```toml
dependencies = [
  "pydantic>=2.8.0",
  "jobfitengine-shared[fuzzy]",
]
```

- [ ] **Step 13: Run all affected suites**

Run: `make test-shared && make test-normalization && make test-deduplication && make test-api`
Expected: PASS for all four. (If a `ModuleNotFoundError` or `ImportError` for a domain enum surfaces, a domain-enum importer was missed — grep `from jobfitengine_normalization.enums import` across `packages` + `apps` + `tests` and confirm every remaining hit imports **only** `NormalizationStatus`/`ExtractionStrategy`/`ValidationStatus`.)

- [ ] **Step 14: Update READMEs**

- `packages/shared/README.md`: add `- \`jobfitengine_shared.enums\` — canonical job-domain enum vocabulary (13 StrEnums; moved from normalization in M14).`
- `packages/normalization/README.md`: note that domain enums now live in `jobfitengine_shared.enums`; `jobfitengine_normalization.enums` holds only the pipeline-state enums (`NormalizationStatus`, `ExtractionStrategy`, `ValidationStatus`).
- `packages/deduplication/README.md`: state it depends on `shared` only (no longer on `normalization`).

- [ ] **Step 15: Lint**

Run: `make lint-shared && make lint-normalization && make lint-deduplication`
Expected: PASS

- [ ] **Step 16: Commit**

```bash
git add -A
git commit -m "M14: move canonical domain enums to shared; drop deduplication->normalization dep

Split normalization/enums.py: the 13 job-domain StrEnums move to
jobfitengine_shared.enums; NormalizationStatus/ExtractionStrategy/ValidationStatus
stay in normalization as pipeline-state enums. Update every domain-enum importer
across normalization, deduplication, apps/api, and tests; split the enum tests;
remove jobfitengine-normalization from deduplication's dependencies. Also closes
a pre-existing gap by adding WfaPolicy to the sentinel sweep.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Task 4: Add the architectural guard test and finalize docs

**Files:**
- Create: `apps/api/tests/test_package_decoupling.py`
- Modify: `TREE.md`

**Interfaces:**
- Consumes: the importable packages `jobfitengine_ingestion`, `jobfitengine_normalization`, `jobfitengine_deduplication` (walks their on-disk source via `module.__file__`).

- [ ] **Step 1: Write the guard test**

Create `apps/api/tests/test_package_decoupling.py`:

```python
"""Architectural guard: pipeline-stage packages must not import each other.

`ingestion`, `normalization`, and `deduplication` may share code only through
`shared` (normalization additionally through `ai` / `llm_gateway`). Because all
packages are co-installed in one environment, a stray sibling import would still
run — this AST scan is what actually enforces the M14 decoupling.
"""

from __future__ import annotations

import ast
import importlib
import pathlib

import pytest

PIPELINE_PACKAGES = {
    "jobfitengine_ingestion",
    "jobfitengine_normalization",
    "jobfitengine_deduplication",
}


def _package_root(name: str) -> pathlib.Path:
    module = importlib.import_module(name)
    assert module.__file__ is not None
    return pathlib.Path(module.__file__).parent


def _imported_top_levels(py_file: pathlib.Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return names


@pytest.mark.parametrize("package", sorted(PIPELINE_PACKAGES))
def test_no_sibling_pipeline_imports(package: str) -> None:
    root = _package_root(package)
    siblings = PIPELINE_PACKAGES - {package}
    offenders: list[str] = []
    for py_file in sorted(root.rglob("*.py")):
        bad = _imported_top_levels(py_file) & siblings
        if bad:
            offenders.append(f"{py_file.relative_to(root)} -> {sorted(bad)}")
    assert not offenders, f"{package} imports sibling pipeline packages:\n" + "\n".join(offenders)
```

- [ ] **Step 2: Run the guard and verify it passes**

Run: `make test-api`
Expected: PASS — `test_no_sibling_pipeline_imports` green for all three packages (Tasks 1-3 removed every sibling import).

- [ ] **Step 3: Confirm the guard actually guards (manual sanity, not committed)**

Temporarily add `from jobfitengine_normalization import enums` to `packages/deduplication/src/jobfitengine_deduplication/merge.py`, run `make test-api`, and confirm `test_no_sibling_pipeline_imports[jobfitengine_deduplication]` **FAILS**. Then revert the line (`git checkout -- packages/deduplication/src/jobfitengine_deduplication/merge.py`).

- [ ] **Step 4: Update `TREE.md`**

Reflect the moved files. Find the affected lines: `grep -nE "urls\.py|mapping\.py|enums\.py" TREE.md`. Remove the `ingestion` `urls.py` / `mapping.py` entries, add `urls.py`, `mapping.py`, and `enums.py` under the `shared` package's `jobfitengine_shared/` tree, and keep the `normalization` `enums.py` entry (now pipeline-only). Match the file's existing indentation/format.

- [ ] **Step 5: Full gate**

Run: `make test && make lint`
Expected: PASS across api, web, and all packages.

- [ ] **Step 6: Commit**

```bash
git add -A
git commit -m "M14: add package-decoupling guard test; update TREE.md

AST scan asserting ingestion/normalization/deduplication never import a sibling
pipeline package — the enforcement that survives co-installation. Refresh TREE.md
for the relocated modules.

Co-Authored-By: Claude Opus 4.8 <noreply@anthropic.com>"
```

---

## Final Verification

- [ ] `make test` — full suite green (api, web, all packages, including the new guard).
- [ ] `make lint` — ruff, mypy, pylint, vulture, web lint all clean.
- [ ] `grep -rn "jobfitengine_ingestion" packages/normalization/src packages/deduplication/src` — no hits.
- [ ] `grep -rn "jobfitengine_normalization" packages/deduplication/src packages/ingestion/src` — no hits.
- [ ] `packages/normalization/pyproject.toml` lists only `jobfitengine-shared[fuzzy]`, `jobfitengine-ai`, `jobfitengine-llm-gateway` as in-repo deps; `packages/deduplication/pyproject.toml` lists only `jobfitengine-shared[fuzzy]`.
