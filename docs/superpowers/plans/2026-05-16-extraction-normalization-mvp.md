# Extraction & Normalization MVP — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the MVP normalization pipeline: a new `packages/normalization` package + a canonical Postgres schema (`companies` / `jobs` / `job_versions` + child tables) + a Celery worker that drains `normalizer_jobs` outbox rows into versioned, query-ready records — plus a developer demo script that exercises the whole pipeline against the seven portals already scraped under `data/raw/ingestion/`.

**Architecture:** Reusable `packages/normalization` (SQLAlchemy-free) defines extractors / transformers / normalizers / validators / pipeline orchestrator and emits Pydantic `NormalizedJobVersion` documents. `apps/api` owns the SQLAlchemy 2 models, the Alembic migration, the `NormalizationService` upsert layer, and the Celery task wrapper — mirroring the iteration-10 ingestion split.

**Tech Stack:** Python 3.12, Pydantic v2, SQLAlchemy 2, Alembic, Postgres 16 (native ENUM types + pg_trgm), BeautifulSoup4, markdownify, python-dateutil, pycountry, rapidfuzz, langdetect, Celery.

**Reference spec:** `docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md` — every design decision lives there. This plan implements it.

---

## File Structure (locked-in before tasks)

```text
packages/normalization/                                  # NEW reusable package (no SQLAlchemy)
  pyproject.toml
  README.md
  src/jobfitengine_normalization/
    __init__.py                                          # package exports
    enums.py                                             # StrEnum mirrors of every Postgres enum
    contracts.py                                         # Pydantic: NormalizedJobVersion + children + envelope
    config.py                                            # FieldMappingConfig Pydantic + loader
    fingerprint.py                                       # sha256-of-canonical-fields helper
    extractors/
      __init__.py
      base.py                                            # ExtractorStrategy protocol + ExtractionResult
      jsonpath.py                                        # delegates to jobfitengine_ingestion.mapping.extract
      regex.py
      html_to_markdown.py
      css_selector.py
      enum_mapping.py                                    # rapidfuzz-powered fuzzy mapping
      literal.py
      heuristic.py
      llm.py                                             # stub: raises NotImplementedError
    transformers/
      __init__.py
      string_cleanup.py
      url_normalize.py                                   # delegates to jobfitengine_ingestion.urls
    normalizers/
      __init__.py
      date.py
      salary.py
      boolean.py
      location.py
      language.py
    validators/
      __init__.py
      type_check.py
      format_check.py
      range_check.py
      enum_check.py
    pipeline.py                                          # NormalizationPipeline (extract→transform→normalize→validate→assemble)
  tests/
    conftest.py
    fixtures/                                            # tiny inline JSON fixtures per portal
      __init__.py
      raw_ashby.json
      raw_lever.json
      raw_actiris.json
      raw_remotive.json
      raw_weworkremotely.json
      raw_workew.json
      raw_realworkfromanywhere.json
      expected_ashby.json
      ... (parallel expected outputs)
    test_enums.py
    test_contracts.py
    test_config.py
    test_fingerprint.py
    test_extractor_jsonpath.py
    test_extractor_regex.py
    test_extractor_html_to_markdown.py
    test_extractor_css_selector.py
    test_extractor_enum_mapping.py
    test_extractor_literal.py
    test_extractor_heuristic.py
    test_extractor_llm_stub.py
    test_transformer_string_cleanup.py
    test_transformer_url_normalize.py
    test_normalizer_date.py
    test_normalizer_salary.py
    test_normalizer_boolean.py
    test_normalizer_location.py
    test_normalizer_language.py
    test_validators.py
    test_pipeline_per_portal.py                          # parametrized over the 7 portals

apps/api/                                                # EXTENDED
  app/
    models/
      canonical.py                                       # NEW: Company, Job, JobVersion, JobLocation, JobLanguage
      __init__.py                                        # MODIFY: import canonical for Base.metadata
    services/
      normalization/
        __init__.py
        service.py                                       # NEW: NormalizationService
    workers/
      normalization_tasks.py                             # NEW: normalize_listing + dispatch_due_normalizer_jobs
      celery_app.py                                      # MODIFY: register tasks + beat schedule entry
  alembic/versions/
    0002_canonical_schema.py                             # NEW: extensions + enums + tables + indexes
  tests/
    test_canonical_models.py                             # NEW: migration round-trip on SQLite
    test_normalization_service.py                        # NEW: service against SQLite
    test_normalization_tasks.py                          # NEW: Celery task wrapper

tests/integration/
  test_normalization_e2e.py                              # NEW: Postgres + MinIO end-to-end

scripts/
  run_normalization_demo.py                              # NEW

config/
  portals.example.yml                                    # MODIFY: add `normalization:` block per portal

docs/components/normalization/
  README.md                                              # NEW component README

docs/database-schema.md                                  # MODIFY: document new tables

Makefile                                                 # MODIFY: add normalize-* + ingest-demo targets
TREE.md                                                  # MODIFY: regenerate
```

---

## Task 1: Bootstrap `packages/normalization` skeleton

**Files:**
- Create: `packages/normalization/pyproject.toml`
- Create: `packages/normalization/README.md`
- Create: `packages/normalization/src/jobfitengine_normalization/__init__.py`
- Create: `packages/normalization/tests/__init__.py`
- Create: `packages/normalization/tests/conftest.py`
- Create: `packages/normalization/tests/test_smoke.py`

- [ ] **Step 1: Write the failing smoke test**

```python
# packages/normalization/tests/test_smoke.py
"""Smoke test: package imports cleanly."""

from __future__ import annotations


def test_package_imports() -> None:
    import jobfitengine_normalization

    assert jobfitengine_normalization.__name__ == "jobfitengine_normalization"
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_smoke.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'jobfitengine_normalization'`.

- [ ] **Step 3: Write the pyproject.toml**

```toml
# packages/normalization/pyproject.toml
[project]
name = "jobfitengine-normalization"
version = "0.1.0"
description = "Deterministic extraction, normalization, and validation of raw scraped job listings into canonical Pydantic contracts"
requires-python = ">=3.12"
dependencies = [
  "pydantic>=2.8.0",
  "PyYAML>=6.0.0",
  "beautifulsoup4>=4.12.0",
  "lxml>=5.2.0",
  "markdownify>=0.13.1",
  "bleach>=6.1.0",
  "python-dateutil>=2.9.0",
  "pycountry>=24.6.1",
  "rapidfuzz>=3.9.0",
  "langdetect>=1.0.9",
  "jobfitengine-ingestion",  # local sibling package, installed editable
]

[project.optional-dependencies]
dev = [
  "pytest>=8.3.0",
  "ruff>=0.6.0",
  "mypy>=1.11.0",
  "pylint>=3.2.0",
]

[tool.ruff]
line-length = 100
target-version = "py312"

[tool.pylint.main]
py-version = "3.12"
jobs = 0

[tool.pylint.format]
max-line-length = 100

[tool.pylint.design]
max-args = 8
max-positional-arguments = 8
max-attributes = 10
max-locals = 20
max-branches = 15
min-public-methods = 1

[tool.pylint.similarities]
min-similarity-lines = 8

[tool.pylint."messages control"]
disable = ["all"]
enable = ["R"]

[tool.pytest.ini_options]
testpaths = ["tests"]

[tool.mypy]
python_version = "3.12"
strict = true
ignore_missing_imports = true

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools.packages.find]
where = ["src"]
include = ["jobfitengine_normalization*"]
```

- [ ] **Step 4: Write the package `__init__.py`**

```python
# packages/normalization/src/jobfitengine_normalization/__init__.py
"""Deterministic extraction + normalization for raw scraped job listings.

The package is SQLAlchemy-free. It transforms raw ``RawScrapeResult``
envelopes from the ingestion subsystem into validated
``NormalizedJobVersion`` Pydantic models. Persistence is the caller's
responsibility (see ``apps/api/app/services/normalization``).
"""

from __future__ import annotations

__all__: list[str] = []
```

- [ ] **Step 5: Write the conftest.py**

```python
# packages/normalization/tests/conftest.py
"""Shared test fixtures for the normalization package."""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running tests from a clone without installing the package.
_PKG_SRC = Path(__file__).resolve().parent.parent / "src"
if _PKG_SRC.exists() and str(_PKG_SRC) not in sys.path:
    sys.path.insert(0, str(_PKG_SRC))

# Also make the sibling ingestion package importable for shared helpers.
_ING_SRC = Path(__file__).resolve().parent.parent.parent / "ingestion" / "src"
if _ING_SRC.exists() and str(_ING_SRC) not in sys.path:
    sys.path.insert(0, str(_ING_SRC))
```

- [ ] **Step 6: Write a minimal README**

```markdown
# jobfitengine-normalization

Deterministic extraction, normalization, and validation of raw scraped job listings.

Consumes ``RawScrapeResult`` envelopes from ``jobfitengine-ingestion`` and produces validated ``NormalizedJobVersion`` Pydantic documents.

See the design spec at `docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md`.

## Local quickstart

```bash
pip install -e ".[dev]"
pytest
```

## Boundary

This package does not touch SQLAlchemy. Persistence lives in `apps/api/app/services/normalization`.
```

- [ ] **Step 7: Install and run the test**

```bash
cd packages/normalization && pip install -e ".[dev]"
python -m pytest tests/test_smoke.py -v
```

Expected: PASS.

- [ ] **Step 8: Commit**

```bash
git add packages/normalization/
git commit -m "Normalization (M1): package scaffold."
```

---

## Task 2: Enum catalog (`enums.py`)

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/enums.py`
- Create: `packages/normalization/tests/test_enums.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/normalization/tests/test_enums.py
"""All enums exist, mirror Postgres values, and have NO unspecified sentinel."""

from __future__ import annotations

import pytest

from jobfitengine_normalization import enums


@pytest.mark.parametrize(
    "enum_cls, expected_values",
    [
        (enums.JobStatus,           {"draft", "active", "possibly_inactive", "inactive", "closed"}),
        (enums.NormalizationStatus, {"pending", "completed", "failed"}),
        (enums.EmploymentType,      {"full_time", "part_time", "contract", "internship",
                                     "temporary", "freelance", "volunteer"}),
        (enums.ContractTerm,        {"permanent", "fixed_term", "temporary",
                                     "seasonal", "apprenticeship"}),
        (enums.Seniority,           {"intern", "junior", "mid", "senior", "lead",
                                     "principal", "staff", "director", "executive"}),
        (enums.RemotePolicy,        {"remote", "hybrid", "onsite"}),
        (enums.WfaPolicy,           {"none", "unlimited", "capped"}),
        (enums.VisaSponsorship,     {"offered", "not_offered", "case_by_case"}),
        (enums.SalaryPeriod,        {"yearly", "monthly", "weekly", "daily", "hourly", "one_time"}),
        (enums.EducationLevel,      {"none", "high_school", "associate",
                                     "bachelor", "master", "phd"}),
        (enums.CefrLevel,           {"a1", "a2", "b1", "b2", "c1", "c2", "native"}),
        (enums.LanguageRequirement, {"required", "preferred", "nice_to_have"}),
        (enums.CompanySize,         {"1-10", "11-50", "51-200", "201-500",
                                     "501-1000", "1001-5000", "5001+"}),
        (enums.CompanyType,         {"startup", "scaleup", "enterprise", "agency",
                                     "non_profit", "government", "educational"}),
        (enums.ExtractionStrategy,  {"jsonpath", "jmespath", "html_to_markdown", "regex",
                                     "css_selector", "xpath", "enum_mapping",
                                     "heuristic", "llm", "literal"}),
        (enums.ValidationStatus,    {"valid", "invalid", "missing", "skipped"}),
    ],
)
def test_enum_values(enum_cls: type, expected_values: set[str]) -> None:
    assert {member.value for member in enum_cls} == expected_values


@pytest.mark.parametrize(
    "enum_cls",
    [
        enums.JobStatus, enums.NormalizationStatus, enums.EmploymentType,
        enums.ContractTerm, enums.Seniority, enums.RemotePolicy,
        enums.VisaSponsorship, enums.SalaryPeriod, enums.EducationLevel,
        enums.CefrLevel, enums.LanguageRequirement, enums.CompanySize,
        enums.CompanyType, enums.ExtractionStrategy, enums.ValidationStatus,
    ],
)
def test_no_unspecified_sentinel(enum_cls: type) -> None:
    forbidden = {"unspecified", "unknown"}
    assert not {m.value for m in enum_cls} & forbidden, (
        f"{enum_cls.__name__} must not contain a sentinel value; use NULL instead"
    )
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_enums.py -v
```

Expected: FAIL with `ImportError: cannot import name 'enums' from 'jobfitengine_normalization'`.

- [ ] **Step 3: Write the enums module**

```python
# packages/normalization/src/jobfitengine_normalization/enums.py
"""StrEnum mirrors of every Postgres native ENUM type used by the canonical schema.

Single source of truth for valid values: Pydantic contracts (this package),
SQLAlchemy ``Enum`` column definitions (``apps/api/app/models/canonical.py``),
and Alembic migrations (``apps/api/alembic/versions/0002_canonical_schema.py``)
must all import from here.

NULL is the only "unknown / missing" value — no enum carries an
``unspecified`` sentinel. See:
  ~/.claude/.../memory/feedback_null_over_unspecified.md
"""

from __future__ import annotations

from enum import StrEnum


class JobStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    POSSIBLY_INACTIVE = "possibly_inactive"
    INACTIVE = "inactive"
    CLOSED = "closed"


class NormalizationStatus(StrEnum):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"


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


class ExtractionStrategy(StrEnum):
    JSONPATH = "jsonpath"
    JMESPATH = "jmespath"
    HTML_TO_MARKDOWN = "html_to_markdown"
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

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_enums.py -v
```

Expected: PASS — 32 tests (16 enum parameterizations × 2 test functions).

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/enums.py \
        packages/normalization/tests/test_enums.py
git commit -m "Normalization (M2): enum catalog (StrEnum source of truth)."
```

---

## Task 3: Pydantic contracts (`contracts.py`)

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/contracts.py`
- Create: `packages/normalization/tests/test_contracts.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/normalization/tests/test_contracts.py
"""NormalizedJobVersion + children validate minimal & full examples."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from jobfitengine_normalization import contracts, enums


def test_normalized_job_version_minimal_valid() -> None:
    nv = contracts.NormalizedJobVersion(
        portal_id="lever-palantir",
        external_id="abc-123",
        canonical_url="https://jobs.lever.co/palantir/abc-123",
        content_hash="sha256:deadbeef",
        normalizer_version="0.1.0",
        normalization_status=enums.NormalizationStatus.COMPLETED,
        normalized_at=datetime(2026, 5, 16, tzinfo=timezone.utc),
        title="Senior Backend Engineer",
        description_markdown="Some description.",
        source_url="https://jobs.lever.co/palantir/abc-123",
        company=contracts.NormalizedCompany(name="Palantir"),
        fingerprint_hash="sha256:cafebabe",
        extraction_metadata={"title": {"strategy": "jsonpath", "validation_status": "valid"}},
    )
    assert nv.title == "Senior Backend Engineer"
    assert nv.company.name == "Palantir"
    assert nv.partial is False
    assert nv.extraction_errors == []


def test_normalized_job_version_partial_flag_requires_errors() -> None:
    """partial=True with empty extraction_errors must fail validation."""

    with pytest.raises(ValidationError, match="partial"):
        contracts.NormalizedJobVersion(
            portal_id="x", external_id="y", canonical_url="https://x", content_hash="h",
            normalizer_version="0", normalization_status=enums.NormalizationStatus.COMPLETED,
            normalized_at=datetime.now(tz=timezone.utc),
            title="t", description_markdown="d", source_url="https://x",
            company=contracts.NormalizedCompany(name="X"),
            fingerprint_hash="h2", extraction_metadata={},
            partial=True, extraction_errors=[],
        )


def test_normalized_location_anywhere_in_world() -> None:
    loc = contracts.NormalizedLocation(raw_text="Anywhere in the World", is_primary=True)
    assert loc.country_iso2 is None
    assert loc.city is None


def test_normalized_language_cefr_breakdown() -> None:
    lang = contracts.NormalizedLanguage(
        language_iso639_1="nl",
        level=enums.CefrLevel.C1,
        requirement=enums.LanguageRequirement.PREFERRED,
        skills_breakdown={"understand": "c1", "write": "c1", "read": "c1", "speak": "c1"},
        raw_text="Néérlandais (atout) C1",
    )
    assert lang.level == enums.CefrLevel.C1
    assert lang.skills_breakdown == {"understand": "c1", "write": "c1", "read": "c1", "speak": "c1"}


def test_salary_min_must_be_le_max() -> None:
    with pytest.raises(ValidationError):
        contracts.NormalizedJobVersion(
            portal_id="x", external_id="y", canonical_url="https://x", content_hash="h",
            normalizer_version="0", normalization_status=enums.NormalizationStatus.COMPLETED,
            normalized_at=datetime.now(tz=timezone.utc),
            title="t", description_markdown="d", source_url="https://x",
            company=contracts.NormalizedCompany(name="X"),
            fingerprint_hash="h2", extraction_metadata={},
            salary_min=100_000, salary_max=50_000,
        )
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_contracts.py -v
```

Expected: FAIL with `ImportError: cannot import name 'contracts'`.

- [ ] **Step 3: Write the contracts module**

```python
# packages/normalization/src/jobfitengine_normalization/contracts.py
"""Pydantic contracts for normalized job records.

These models are the package's public output. They mirror the canonical
schema but live independently so the package stays SQLAlchemy-free.
Persistence layers convert them to ORM rows.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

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


class NormalizedCompany(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    website_url: str | None = None
    logo_url: str | None = None
    hq_country_iso2: str | None = None
    company_size_bucket: CompanySize | None = None
    company_type: CompanyType | None = None


class NormalizedLocation(BaseModel):
    model_config = ConfigDict(frozen=True)

    raw_text: str
    country_iso2: str | None = None
    region: str | None = None
    city: str | None = None
    is_primary: bool = False

    @field_validator("country_iso2")
    @classmethod
    def _country_upper(cls, v: str | None) -> str | None:
        return v.upper() if v else v


class NormalizedLanguage(BaseModel):
    model_config = ConfigDict(frozen=True)

    language_iso639_1: str
    requirement: LanguageRequirement
    level: CefrLevel | None = None
    skills_breakdown: dict[str, str] | None = None
    raw_text: str

    @field_validator("language_iso639_1")
    @classmethod
    def _lang_lower(cls, v: str) -> str:
        return v.lower()


class ExtractionError(BaseModel):
    model_config = ConfigDict(frozen=True)

    field: str
    strategies_attempted: list[str] = Field(default_factory=list)
    reason: str
    severity: str = "warning"


class NormalizedJobVersion(BaseModel):
    """Output of the normalization pipeline.

    Maps 1:1 to a future ``job_versions`` row. The persistence layer
    derives the FK to ``raw_listing_snapshots`` from ``content_hash``.
    """

    model_config = ConfigDict(frozen=True)

    # Lineage
    portal_id: str
    external_id: str
    canonical_url: str
    content_hash: str
    normalizer_version: str
    normalization_status: NormalizationStatus
    normalized_at: datetime

    # Display & identity
    title: str
    description_markdown: str
    description_plain: str | None = None
    apply_url: str | None = None
    posted_at: datetime | None = None
    valid_through: datetime | None = None
    source_url: str
    language_of_listing: str | None = None

    # Employment shape
    employment_type: EmploymentType | None = None
    contract_term: ContractTerm | None = None
    seniority: Seniority | None = None
    category: str | None = None
    job_team: str | None = None
    job_department: str | None = None

    # Location flexibility
    remote_policy: RemotePolicy | None = None
    work_from_anywhere: WfaPolicy | None = None
    wfa_days_per_year: int | None = Field(default=None, ge=0, le=366)
    timezone_overlap_hours: int | None = Field(default=None, ge=0, le=24)
    relocation_offered: bool | None = None
    visa_sponsorship: VisaSponsorship | None = None

    # Compensation
    salary_min: Decimal | None = Field(default=None, ge=0)
    salary_max: Decimal | None = Field(default=None, ge=0)
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    salary_equity: bool | None = None
    salary_commission: bool | None = None
    salary_tiers_raw: list[dict[str, Any]] | None = None

    # Experience & skills
    experience_min_years: Decimal | None = Field(default=None, ge=0, le=80)
    experience_max_years: Decimal | None = Field(default=None, ge=0, le=80)
    education_min: EducationLevel | None = None
    skills_raw: str | None = None
    skills: list[str] | None = None

    # Provenance & errors
    extraction_metadata: dict[str, Any] = Field(default_factory=dict)
    extraction_errors: list[ExtractionError] = Field(default_factory=list)
    partial: bool = False
    fingerprint_hash: str

    # Children
    company: NormalizedCompany
    locations: list[NormalizedLocation] = Field(default_factory=list)
    languages: list[NormalizedLanguage] = Field(default_factory=list)

    @field_validator("salary_currency")
    @classmethod
    def _currency_upper(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if len(v) != 3:
            raise ValueError("salary_currency must be ISO 4217 (3 letters)")
        return v.upper()

    @field_validator("language_of_listing")
    @classmethod
    def _lang_lower(cls, v: str | None) -> str | None:
        return v.lower() if v else v

    @model_validator(mode="after")
    def _check_salary_range(self) -> NormalizedJobVersion:
        if (self.salary_min is not None and self.salary_max is not None
                and self.salary_min > self.salary_max):
            raise ValueError("salary_min must be <= salary_max")
        return self

    @model_validator(mode="after")
    def _check_experience_range(self) -> NormalizedJobVersion:
        if (self.experience_min_years is not None
                and self.experience_max_years is not None
                and self.experience_min_years > self.experience_max_years):
            raise ValueError("experience_min_years must be <= experience_max_years")
        return self

    @model_validator(mode="after")
    def _check_partial_consistent(self) -> NormalizedJobVersion:
        if self.partial and not self.extraction_errors:
            raise ValueError("partial=True requires at least one extraction_errors entry")
        return self
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_contracts.py -v
```

Expected: PASS — 5 tests.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/contracts.py \
        packages/normalization/tests/test_contracts.py
git commit -m "Normalization (M3): Pydantic contracts for canonical output."
```

---

(Tasks 4–25 follow in subsequent appends to this file. Continue reading sequentially.)

---

## Task 4: SQLAlchemy 2 canonical models (`canonical.py`)

**Files:**
- Create: `apps/api/app/models/canonical.py`
- Modify: `apps/api/app/models/__init__.py` (register imports)
- Create: `apps/api/tests/test_canonical_models.py`

- [ ] **Step 1: Write the failing test**

```python
# apps/api/tests/test_canonical_models.py
"""Canonical models import cleanly and Base.metadata picks them up."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical


@pytest.fixture()
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def test_models_registered() -> None:
    names = {t.name for t in Base.metadata.tables.values()}
    for t in {"companies", "jobs", "job_versions", "job_locations", "job_languages"}:
        assert t in names, f"{t} missing from Base.metadata"


def test_full_insert_roundtrip(engine) -> None:
    with Session(engine) as s:
        company = canonical.Company(
            name_canonical="palantir",
            display_name="Palantir",
        )
        s.add(company)
        s.flush()

        portal_uid = uuid.uuid4()
        # Forge an ingestion_portals + source_listing_refs row directly via SQL
        # so the FKs resolve. The fixture's in-memory SQLite Base.metadata
        # already includes ingestion tables via app.models package imports.
        from app.models import ingestion as ing

        portal = ing.IngestionPortal(id=portal_uid, portal_id="lever-x", name="Lever X")
        s.add(portal)

        listing_ref = ing.SourceListingRef(
            portal_uid=portal_uid,
            external_id="abc-123",
            canonical_url="https://x/abc-123",
            listing_url="https://x/abc-123",
        )
        s.add(listing_ref)
        s.flush()

        job = canonical.Job(
            company_id=company.id,
            portal_uid=portal_uid,
            external_id="abc-123",
            canonical_url="https://x/abc-123",
            source_listing_ref_uid=listing_ref.id,
            first_seen_at=datetime.now(tz=timezone.utc),
            last_seen_at=datetime.now(tz=timezone.utc),
        )
        s.add(job)
        s.flush()

        version = canonical.JobVersion(
            job_id=job.id,
            content_hash="sha256:abc",
            normalizer_version="0.1.0",
            normalization_status="completed",
            normalized_at=datetime.now(tz=timezone.utc),
            is_current=True,
            title="Senior Engineer",
            description_markdown="hello",
            source_url="https://x/abc-123",
            extraction_metadata={},
            extraction_errors=[],
            fingerprint_hash="sha256:fp",
        )
        s.add(version)
        s.flush()

        s.add(canonical.JobLocation(
            job_version_id=version.id,
            raw_text="Anywhere in the World",
            is_primary=True,
        ))
        s.add(canonical.JobLanguage(
            job_version_id=version.id,
            language_iso639_1="en",
            requirement="required",
            raw_text="English required",
        ))
        s.commit()

        loaded = s.get(canonical.JobVersion, version.id)
        assert loaded is not None
        assert loaded.title == "Senior Engineer"
        assert loaded.locations[0].raw_text == "Anywhere in the World"
        assert loaded.languages[0].language_iso639_1 == "en"
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && pytest tests/test_canonical_models.py -v
```

Expected: FAIL with `ImportError: cannot import name 'canonical'`.

- [ ] **Step 3: Write the canonical models**

```python
# apps/api/app/models/canonical.py
"""SQLAlchemy 2 models for the canonical job schema.

Companion to the ingestion-state models in ``ingestion.py``. Persistence
of normalized job records produced by ``packages/normalization``.

Enums are declared via ``sqlalchemy.Enum(PyStrEnum, name='...', create_type=True)``
so the same model definitions work on Postgres (native ENUM types) and
on SQLite (VARCHAR + CHECK) for unit tests.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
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


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _pg_enum(py_enum_cls: type, name: str) -> SAEnum:
    """One place that decides how every canonical enum is declared."""
    return SAEnum(
        py_enum_cls,
        name=name,
        create_type=True,
        values_callable=lambda e: [m.value for m in e],
        native_enum=True,
    )


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name_canonical: Mapped[str] = mapped_column(
        String(512), unique=True, nullable=False, index=True
    )
    display_name: Mapped[str] = mapped_column(String(512), nullable=False)
    website_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    logo_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    hq_country_iso2: Mapped[str | None] = mapped_column(String(2), nullable=True)
    company_size_bucket: Mapped[CompanySize | None] = mapped_column(
        _pg_enum(CompanySize, "company_size_enum"), nullable=True
    )
    company_type: Mapped[CompanyType | None] = mapped_column(
        _pg_enum(CompanyType, "company_type_enum"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    portal_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("ingestion_portals.id", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    external_id: Mapped[str] = mapped_column(String(255), nullable=False)
    canonical_url: Mapped[str] = mapped_column(String(2048), nullable=False)
    source_listing_ref_uid: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("source_listing_refs.id", ondelete="RESTRICT"),
        nullable=False, unique=True,
    )
    status: Mapped[JobStatus] = mapped_column(
        _pg_enum(JobStatus, "job_status_enum"),
        nullable=False, default=JobStatus.ACTIVE,
    )
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow
    )

    versions: Mapped[list[JobVersion]] = relationship(
        back_populates="job", cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("portal_uid", "external_id", name="uq_jobs_portal_external"),
        Index("ix_jobs_company_status", "company_id", "status"),
    )


class JobVersion(Base):
    __tablename__ = "job_versions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    raw_snapshot_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("raw_listing_snapshots.id", ondelete="RESTRICT"),
        nullable=True,
    )
    normalizer_job_uid: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("normalizer_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    content_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    normalization_status: Mapped[NormalizationStatus] = mapped_column(
        _pg_enum(NormalizationStatus, "normalization_status_enum"),
        nullable=False,
    )
    normalized_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow,
    )
    normalizer_version: Mapped[str] = mapped_column(String(64), nullable=False)

    # Display & identity
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    description_plain: Mapped[str | None] = mapped_column(Text, nullable=True)
    apply_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    language_of_listing: Mapped[str | None] = mapped_column(String(2), nullable=True)

    # Employment shape
    employment_type: Mapped[EmploymentType | None] = mapped_column(
        _pg_enum(EmploymentType, "employment_type_enum"), nullable=True,
    )
    contract_term: Mapped[ContractTerm | None] = mapped_column(
        _pg_enum(ContractTerm, "contract_term_enum"), nullable=True,
    )
    seniority: Mapped[Seniority | None] = mapped_column(
        _pg_enum(Seniority, "seniority_enum"), nullable=True,
    )
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_team: Mapped[str | None] = mapped_column(Text, nullable=True)
    job_department: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Location flexibility
    remote_policy: Mapped[RemotePolicy | None] = mapped_column(
        _pg_enum(RemotePolicy, "remote_policy_enum"), nullable=True,
    )
    work_from_anywhere: Mapped[WfaPolicy | None] = mapped_column(
        _pg_enum(WfaPolicy, "wfa_policy_enum"), nullable=True,
    )
    wfa_days_per_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timezone_overlap_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    relocation_offered: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    visa_sponsorship: Mapped[VisaSponsorship | None] = mapped_column(
        _pg_enum(VisaSponsorship, "visa_sponsorship_enum"), nullable=True,
    )

    # Compensation
    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    salary_period: Mapped[SalaryPeriod | None] = mapped_column(
        _pg_enum(SalaryPeriod, "salary_period_enum"), nullable=True,
    )
    salary_equity: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    salary_commission: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    salary_tiers_raw: Mapped[Any | None] = mapped_column(JSON, nullable=True)

    # Experience & skills
    experience_min_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    experience_max_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    education_min: Mapped[EducationLevel | None] = mapped_column(
        _pg_enum(EducationLevel, "education_level_enum"), nullable=True,
    )
    skills_raw: Mapped[str | None] = mapped_column(Text, nullable=True)
    # ARRAY(Text) on Postgres; JSON list on SQLite — SQLAlchemy renders both.
    skills: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text).with_variant(JSON, "sqlite"), nullable=True,
    )

    # Provenance & errors
    extraction_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    extraction_errors: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list,
    )
    partial: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    fingerprint_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow,
    )

    job: Mapped[Job] = relationship(back_populates="versions")
    locations: Mapped[list[JobLocation]] = relationship(
        back_populates="version", cascade="all, delete-orphan",
    )
    languages: Mapped[list[JobLanguage]] = relationship(
        back_populates="version", cascade="all, delete-orphan",
    )

    __table_args__ = (
        UniqueConstraint("job_id", "content_hash", name="uq_job_versions_job_content"),
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="ck_job_versions_salary_range",
        ),
        CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL "
            "OR experience_min_years <= experience_max_years",
            name="ck_job_versions_experience_range",
        ),
        CheckConstraint(
            "wfa_days_per_year IS NULL OR (wfa_days_per_year BETWEEN 0 AND 366)",
            name="ck_job_versions_wfa_days_range",
        ),
        CheckConstraint(
            "timezone_overlap_hours IS NULL OR (timezone_overlap_hours BETWEEN 0 AND 24)",
            name="ck_job_versions_tz_overlap_range",
        ),
    )


class JobLocation(Base):
    __tablename__ = "job_locations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_versions.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    country_iso2: Mapped[str | None] = mapped_column(String(2), nullable=True)
    region: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    version: Mapped[JobVersion] = relationship(back_populates="locations")


class JobLanguage(Base):
    __tablename__ = "job_languages"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_versions.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    language_iso639_1: Mapped[str] = mapped_column(String(2), nullable=False)
    level: Mapped[CefrLevel | None] = mapped_column(
        _pg_enum(CefrLevel, "cefr_level_enum"), nullable=True,
    )
    requirement: Mapped[LanguageRequirement] = mapped_column(
        _pg_enum(LanguageRequirement, "language_requirement_enum"), nullable=False,
    )
    skills_breakdown: Mapped[dict[str, str] | None] = mapped_column(JSON, nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)

    version: Mapped[JobVersion] = relationship(back_populates="languages")

    __table_args__ = (
        UniqueConstraint(
            "job_version_id", "language_iso639_1",
            name="uq_job_languages_version_lang",
        ),
    )
```

- [ ] **Step 4: Update the models package init**

```python
# apps/api/app/models/__init__.py
"""Importing this package registers every model with Base.metadata."""

from __future__ import annotations

from . import canonical, ingestion  # noqa: F401  (side-effect: register metadata)
```

(If the file already exists, replace it with the above — the import side effects are what matter.)

- [ ] **Step 5: Run the test to verify it passes**

```bash
cd apps/api && pytest tests/test_canonical_models.py -v
```

Expected: PASS — both tests green.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/models/canonical.py \
        apps/api/app/models/__init__.py \
        apps/api/tests/test_canonical_models.py
git commit -m "Normalization (M4): SQLAlchemy canonical models (companies/jobs/versions/locations/languages)."
```

---

## Task 5: Alembic migration `0002_canonical_schema`

**Files:**
- Create: `apps/api/alembic/versions/0002_canonical_schema.py`
- Modify: `apps/api/tests/test_canonical_models.py` (add a migration round-trip)

- [ ] **Step 1: Add the failing migration round-trip test**

Append to `apps/api/tests/test_canonical_models.py`:

```python
def test_migration_applies_and_creates_canonical_tables(tmp_path) -> None:
    """Apply the canonical migration to a file-backed SQLite DB and verify tables."""

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    db_url = f"sqlite:///{tmp_path}/test.db"

    cfg = Config()
    # Path is relative to pytest's CWD (apps/api/). For pytest invocations
    # from the repo root, change this to "apps/api/alembic".
    cfg.set_main_option("script_location", "alembic")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")

    eng = create_engine(db_url)
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    for t in {"companies", "jobs", "job_versions", "job_locations", "job_languages"}:
        assert t in tables, f"{t} not created by migration"

    command.downgrade(cfg, "0001_ingestion_state")
    insp = inspect(eng)
    tables = set(insp.get_table_names())
    for t in {"companies", "jobs", "job_versions", "job_locations", "job_languages"}:
        assert t not in tables, f"{t} not dropped by downgrade"
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && pytest tests/test_canonical_models.py::test_migration_applies_and_creates_canonical_tables -v
```

Expected: FAIL with `Can't locate revision identified by 'head'` or "table already exists" depending on state — point is, no canonical migration exists yet.

- [ ] **Step 3: Write the migration**

```python
# apps/api/alembic/versions/0002_canonical_schema.py
"""canonical job schema

Revision ID: 0002_canonical_schema
Revises: 0001_ingestion_state
Create Date: 2026-05-16 14:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_canonical_schema"
down_revision: Union[str, None] = "0001_ingestion_state"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Match the StrEnum mirrors in jobfitengine_normalization.enums verbatim.
_JOB_STATUS = ("draft", "active", "possibly_inactive", "inactive", "closed")
_NORM_STATUS = ("pending", "completed", "failed")
_EMPLOYMENT_TYPE = ("full_time", "part_time", "contract", "internship",
                    "temporary", "freelance", "volunteer")
_CONTRACT_TERM = ("permanent", "fixed_term", "temporary", "seasonal", "apprenticeship")
_SENIORITY = ("intern", "junior", "mid", "senior", "lead",
              "principal", "staff", "director", "executive")
_REMOTE_POLICY = ("remote", "hybrid", "onsite")
_WFA_POLICY = ("none", "unlimited", "capped")
_VISA = ("offered", "not_offered", "case_by_case")
_SALARY_PERIOD = ("yearly", "monthly", "weekly", "daily", "hourly", "one_time")
_EDUCATION = ("none", "high_school", "associate", "bachelor", "master", "phd")
_CEFR = ("a1", "a2", "b1", "b2", "c1", "c2", "native")
_LANG_REQ = ("required", "preferred", "nice_to_have")
_COMPANY_SIZE = ("1-10", "11-50", "51-200", "201-500", "501-1000", "1001-5000", "5001+")
_COMPANY_TYPE = ("startup", "scaleup", "enterprise", "agency",
                 "non_profit", "government", "educational")


def _enum(name: str, values: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=True, create_type=True)


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    if is_pg:
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")

    op.create_table(
        "companies",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name_canonical", sa.String(512), nullable=False, unique=True),
        sa.Column("display_name", sa.String(512), nullable=False),
        sa.Column("website_url", sa.Text(), nullable=True),
        sa.Column("logo_url", sa.Text(), nullable=True),
        sa.Column("hq_country_iso2", sa.String(2), nullable=True),
        sa.Column("company_size_bucket", _enum("company_size_enum", _COMPANY_SIZE), nullable=True),
        sa.Column("company_type", _enum("company_type_enum", _COMPANY_TYPE), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_companies_name_canonical", "companies", ["name_canonical"])
    op.create_index(
        "ix_companies_country_size",
        "companies",
        ["hq_country_iso2", "company_size_bucket"],
    )

    op.create_table(
        "jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("company_id", sa.Uuid(),
                  sa.ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("portal_uid", sa.Uuid(),
                  sa.ForeignKey("ingestion_portals.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("canonical_url", sa.String(2048), nullable=False),
        sa.Column("source_listing_ref_uid", sa.Uuid(),
                  sa.ForeignKey("source_listing_refs.id", ondelete="RESTRICT"),
                  nullable=False, unique=True),
        sa.Column("status", _enum("job_status_enum", _JOB_STATUS),
                  nullable=False, server_default="active"),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("portal_uid", "external_id", name="uq_jobs_portal_external"),
    )
    op.create_index("ix_jobs_company_id", "jobs", ["company_id"])
    op.create_index("ix_jobs_portal_uid", "jobs", ["portal_uid"])
    op.create_index(
        "ix_jobs_company_status_active",
        "jobs", ["company_id", "status"],
        postgresql_where=sa.text("status = 'active'"),
    )

    op.create_table(
        "job_versions",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("job_id", sa.Uuid(), sa.ForeignKey("jobs.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("raw_snapshot_uid", sa.Uuid(),
                  sa.ForeignKey("raw_listing_snapshots.id", ondelete="RESTRICT"),
                  nullable=True),
        sa.Column("normalizer_job_uid", sa.Uuid(),
                  sa.ForeignKey("normalizer_jobs.id", ondelete="SET NULL"),
                  nullable=True),
        sa.Column("content_hash", sa.String(128), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("normalization_status", _enum("normalization_status_enum", _NORM_STATUS),
                  nullable=False),
        sa.Column("normalized_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("normalizer_version", sa.String(64), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description_markdown", sa.Text(), nullable=False),
        sa.Column("description_plain", sa.Text(), nullable=True),
        sa.Column("apply_url", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_through", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("language_of_listing", sa.String(2), nullable=True),
        sa.Column("employment_type", _enum("employment_type_enum", _EMPLOYMENT_TYPE), nullable=True),
        sa.Column("contract_term", _enum("contract_term_enum", _CONTRACT_TERM), nullable=True),
        sa.Column("seniority", _enum("seniority_enum", _SENIORITY), nullable=True),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("job_team", sa.Text(), nullable=True),
        sa.Column("job_department", sa.Text(), nullable=True),
        sa.Column("remote_policy", _enum("remote_policy_enum", _REMOTE_POLICY), nullable=True),
        sa.Column("work_from_anywhere", _enum("wfa_policy_enum", _WFA_POLICY), nullable=True),
        sa.Column("wfa_days_per_year", sa.Integer(), nullable=True),
        sa.Column("timezone_overlap_hours", sa.Integer(), nullable=True),
        sa.Column("relocation_offered", sa.Boolean(), nullable=True),
        sa.Column("visa_sponsorship", _enum("visa_sponsorship_enum", _VISA), nullable=True),
        sa.Column("salary_min", sa.Numeric(12, 2), nullable=True),
        sa.Column("salary_max", sa.Numeric(12, 2), nullable=True),
        sa.Column("salary_currency", sa.String(3), nullable=True),
        sa.Column("salary_period", _enum("salary_period_enum", _SALARY_PERIOD), nullable=True),
        sa.Column("salary_equity", sa.Boolean(), nullable=True),
        sa.Column("salary_commission", sa.Boolean(), nullable=True),
        sa.Column("salary_tiers_raw", sa.JSON(), nullable=True),
        sa.Column("experience_min_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("experience_max_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("education_min", _enum("education_level_enum", _EDUCATION), nullable=True),
        sa.Column("skills_raw", sa.Text(), nullable=True),
        sa.Column(
            "skills",
            postgresql.ARRAY(sa.Text()).with_variant(sa.JSON(), "sqlite"),
            nullable=True,
        ),
        sa.Column("extraction_metadata", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("extraction_errors", sa.JSON(), nullable=False, server_default="[]"),
        sa.Column("partial", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("fingerprint_hash", sa.String(128), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("job_id", "content_hash", name="uq_job_versions_job_content"),
        sa.CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="ck_job_versions_salary_range",
        ),
        sa.CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL "
            "OR experience_min_years <= experience_max_years",
            name="ck_job_versions_experience_range",
        ),
        sa.CheckConstraint(
            "wfa_days_per_year IS NULL OR (wfa_days_per_year BETWEEN 0 AND 366)",
            name="ck_job_versions_wfa_days_range",
        ),
        sa.CheckConstraint(
            "timezone_overlap_hours IS NULL OR (timezone_overlap_hours BETWEEN 0 AND 24)",
            name="ck_job_versions_tz_overlap_range",
        ),
    )
    op.create_index("ix_job_versions_job_id", "job_versions", ["job_id"])
    op.create_index(
        "ux_job_versions_current", "job_versions", ["job_id"],
        unique=True, postgresql_where=sa.text("is_current"),
    )
    op.create_index(
        "ix_job_versions_facets", "job_versions",
        ["employment_type", "seniority", "remote_policy",
         sa.text("posted_at DESC")],
        postgresql_where=sa.text("is_current"),
    )
    op.create_index(
        "ix_job_versions_salary", "job_versions",
        ["salary_currency", "salary_period", "salary_min", "salary_max"],
        postgresql_where=sa.text("is_current AND salary_min IS NOT NULL"),
    )
    op.create_index(
        "ix_job_versions_visa", "job_versions", ["visa_sponsorship"],
        postgresql_where=sa.text("is_current AND visa_sponsorship IS NOT NULL"),
    )
    op.create_index(
        "ix_job_versions_wfa", "job_versions",
        ["work_from_anywhere", "wfa_days_per_year"],
        postgresql_where=sa.text("is_current AND work_from_anywhere IS NOT NULL"),
    )
    op.create_index(
        "ix_job_versions_posted", "job_versions", [sa.text("posted_at DESC")],
        postgresql_where=sa.text("is_current"),
    )
    op.create_index(
        "ix_job_versions_fingerprint", "job_versions", ["fingerprint_hash"],
        postgresql_where=sa.text("is_current"),
    )
    if is_pg:
        op.execute(
            "CREATE INDEX ix_job_versions_extraction_metadata_gin "
            "ON job_versions USING gin (extraction_metadata jsonb_path_ops)"
        )
        op.execute(
            "CREATE INDEX ix_job_versions_skills_gin "
            "ON job_versions USING gin (skills) "
            "WHERE is_current AND skills IS NOT NULL"
        )

    op.create_table(
        "job_locations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("job_version_id", sa.Uuid(),
                  sa.ForeignKey("job_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("country_iso2", sa.String(2), nullable=True),
        sa.Column("region", sa.String(255), nullable=True),
        sa.Column("city", sa.String(255), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_job_locations_job_version_id", "job_locations", ["job_version_id"])
    op.create_index(
        "ix_job_locations_country", "job_locations", ["country_iso2"],
        postgresql_where=sa.text("country_iso2 IS NOT NULL"),
    )
    if is_pg:
        op.execute(
            "CREATE INDEX ix_job_locations_city_trgm "
            "ON job_locations USING gin (city gin_trgm_ops) "
            "WHERE city IS NOT NULL"
        )

    op.create_table(
        "job_languages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("job_version_id", sa.Uuid(),
                  sa.ForeignKey("job_versions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("language_iso639_1", sa.String(2), nullable=False),
        sa.Column("level", _enum("cefr_level_enum", _CEFR), nullable=True),
        sa.Column("requirement", _enum("language_requirement_enum", _LANG_REQ), nullable=False),
        sa.Column("skills_breakdown", sa.JSON(), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.UniqueConstraint("job_version_id", "language_iso639_1",
                            name="uq_job_languages_version_lang"),
    )
    op.create_index("ix_job_languages_job_version_id", "job_languages", ["job_version_id"])
    op.create_index("ix_job_languages_lang_level", "job_languages",
                    ["language_iso639_1", "level"])


def downgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    op.drop_table("job_languages")
    op.drop_table("job_locations")
    op.drop_table("job_versions")
    op.drop_table("jobs")
    op.drop_table("companies")

    if is_pg:
        for type_name in (
            "company_size_enum", "company_type_enum", "job_status_enum",
            "normalization_status_enum", "employment_type_enum",
            "contract_term_enum", "seniority_enum", "remote_policy_enum",
            "wfa_policy_enum", "visa_sponsorship_enum", "salary_period_enum",
            "education_level_enum", "cefr_level_enum", "language_requirement_enum",
        ):
            op.execute(f"DROP TYPE IF EXISTS {type_name}")
```

- [ ] **Step 4: Run the migration test**

```bash
cd apps/api && pytest tests/test_canonical_models.py -v
```

Expected: PASS — all three tests green.

- [ ] **Step 5: Commit**

```bash
git add apps/api/alembic/versions/0002_canonical_schema.py \
        apps/api/tests/test_canonical_models.py
git commit -m "Normalization (M5): Alembic migration for canonical schema + enum types."
```

---

## Task 6: Field-mapping config loader (`config.py`)

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/config.py`
- Create: `packages/normalization/tests/test_config.py`
- Create: `packages/normalization/tests/fixtures/sample_normalization.yml`

- [ ] **Step 1: Write the failing test**

```python
# packages/normalization/tests/test_config.py
"""FieldMappingConfig loads & validates per-portal mapping blocks."""

from __future__ import annotations

from pathlib import Path

import pytest

from jobfitengine_normalization import config


def test_load_skips_portals_without_normalization_block(tmp_path: Path) -> None:
    p = tmp_path / "portals.yml"
    p.write_text(
        "version: 1\n"
        "portals:\n"
        "  - id: lever-palantir\n"
        "    name: Lever - Palantir\n"
        "    enabled: true\n"
        "    base_url: https://x\n"
        "    default_driver: json_api\n"
        "    normalization:\n"
        "      fields:\n"
        "        title:\n"
        "          - {strategy: jsonpath, path: raw.title}\n"
        "      enum_mappings:\n"
        "        employment_type:\n"
        "          full-time: full_time\n"
        "          FULL_TIME: full_time\n"
        "  - id: no-norm\n"
        "    name: No Norm\n"
        "    enabled: true\n"
        "    base_url: https://x\n"
        "    default_driver: json_api\n"
    )

    mappings = config.load_normalization_configs(str(p))

    assert "lever-palantir" in mappings
    assert "no-norm" not in mappings
    palantir = mappings["lever-palantir"]
    assert palantir.fields["title"][0].strategy == "jsonpath"
    assert palantir.fields["title"][0].path == "raw.title"
    assert palantir.enum_mappings["employment_type"]["full-time"] == "full_time"


def test_field_strategy_requires_known_strategy_name(tmp_path: Path) -> None:
    p = tmp_path / "portals.yml"
    p.write_text(
        "version: 1\n"
        "portals:\n"
        "  - id: x\n"
        "    name: X\n"
        "    enabled: true\n"
        "    base_url: https://x\n"
        "    default_driver: json_api\n"
        "    normalization:\n"
        "      fields:\n"
        "        title:\n"
        "          - {strategy: telepathy, path: raw.title}\n"
    )

    with pytest.raises(config.ConfigValidationError):
        config.load_normalization_configs(str(p))
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_config.py -v
```

Expected: FAIL with `ImportError: cannot import name 'config'`.

- [ ] **Step 3: Write the config module**

```python
# packages/normalization/src/jobfitengine_normalization/config.py
"""Per-portal field-mapping config loader.

Reads ``config/portals.example.yml`` (the same file the ingestion package
loads) and extracts the optional ``normalization:`` block from each portal
entry. Portals without a ``normalization`` block are silently skipped
(they're not yet wired up for normalization).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .enums import ExtractionStrategy


class ConfigValidationError(ValueError):
    """Raised when a per-portal normalization config fails validation."""


class FieldStrategy(BaseModel):
    """One ordered fallback for a target field."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    strategy: str
    path: str | None = None
    pattern: str | None = None
    value: Any = None
    prompt: str | None = None
    timeout_seconds: float | None = None

    @field_validator("strategy")
    @classmethod
    def _strategy_known(cls, v: str) -> str:
        if v not in {s.value for s in ExtractionStrategy}:
            raise ValueError(
                f"unknown strategy {v!r}; allowed: "
                f"{sorted(s.value for s in ExtractionStrategy)}"
            )
        return v


class LLMNormalizationConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    prompt_key: str
    timeout_seconds: float = 10.0
    max_retries: int = 2


class FieldMappingConfig(BaseModel):
    """Per-portal normalization rules."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    fields: dict[str, list[FieldStrategy]] = Field(default_factory=dict)
    enum_mappings: dict[str, dict[str, str]] = Field(default_factory=dict)
    llm: LLMNormalizationConfig | None = None


def load_normalization_configs(path: str | Path) -> dict[str, FieldMappingConfig]:
    """Return ``{portal_id: FieldMappingConfig}`` for every portal that has one."""

    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "portals" not in data:
        raise ConfigValidationError(f"{path}: missing 'portals' key")

    out: dict[str, FieldMappingConfig] = {}
    for entry in data["portals"]:
        portal_id = entry.get("id")
        if not portal_id:
            raise ConfigValidationError(f"portal entry missing 'id': {entry!r}")
        block = entry.get("normalization")
        if block is None:
            continue
        try:
            out[portal_id] = FieldMappingConfig.model_validate(block)
        except ValidationError as exc:
            raise ConfigValidationError(
                f"invalid normalization block for portal {portal_id!r}: {exc}"
            ) from exc
    return out
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_config.py -v
```

Expected: PASS — 2 tests.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/config.py \
        packages/normalization/tests/test_config.py
git commit -m "Normalization (M6): per-portal FieldMappingConfig loader."
```

---

## Task 7: Extractor base + result type

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/__init__.py`
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/base.py`

- [ ] **Step 1: Write the base + result type**

```python
# packages/normalization/src/jobfitengine_normalization/extractors/__init__.py
from __future__ import annotations

from .base import ExtractionResult, ExtractorContext, ExtractorStrategy

__all__ = ["ExtractionResult", "ExtractorContext", "ExtractorStrategy"]
```

```python
# packages/normalization/src/jobfitengine_normalization/extractors/base.py
"""Protocols + value types shared by every extractor strategy.

Extractors are pure functions of (raw envelope, source-trace, strategy config).
They return ``ExtractionResult`` carrying the raw value, the strategy
identifier, and the source-path string for provenance. Normalization,
validation, and persistence are downstream concerns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from ..config import FieldStrategy


@dataclass(frozen=True, slots=True)
class ExtractorContext:
    raw: dict[str, Any]               # the ``raw`` block of the scrape envelope
    envelope: dict[str, Any]          # the whole envelope (for tier-2 metadata lookups)


@dataclass(frozen=True, slots=True)
class ExtractionResult:
    found: bool
    raw_value: Any = None
    source_path: str | None = None    # e.g. "raw.title" / "regex:€\\d+ on raw.body_text"
    strategy: str = ""                # ExtractionStrategy.value
    error: str | None = None          # populated when found=False due to a recoverable error


class ExtractorStrategy(Protocol):
    """Interface every concrete extractor implements."""

    name: str  # matches an ExtractionStrategy value

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult: ...
```

- [ ] **Step 2: Smoke-test the import**

```bash
cd packages/normalization && python -c "from jobfitengine_normalization.extractors import ExtractorStrategy, ExtractionResult, ExtractorContext; print('ok')"
```

Expected: `ok`.

- [ ] **Step 3: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/
git commit -m "Normalization (M7): extractor base protocol + ExtractionResult."
```

---

## Task 8: `jsonpath` extractor (TDD)

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/jsonpath.py`
- Create: `packages/normalization/tests/test_extractor_jsonpath.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/normalization/tests/test_extractor_jsonpath.py
from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.jsonpath import JsonPathExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_simple_path() -> None:
    ext = JsonPathExtractor()
    res = ext.extract(
        FieldStrategy(strategy="jsonpath", path="raw.title"),
        _ctx({"title": "Senior Engineer"}),
    )
    assert res.found and res.raw_value == "Senior Engineer"
    assert res.source_path == "raw.title"
    assert res.strategy == "jsonpath"


def test_indexed_path() -> None:
    ext = JsonPathExtractor()
    res = ext.extract(
        FieldStrategy(strategy="jsonpath",
                      path="raw.compensation.compensationTiers[0].components[0].minValue"),
        _ctx({"compensation": {"compensationTiers": [
            {"components": [{"minValue": 120000}]}]}}),
    )
    assert res.found and res.raw_value == 120000


def test_missing_path_returns_not_found() -> None:
    ext = JsonPathExtractor()
    res = ext.extract(
        FieldStrategy(strategy="jsonpath", path="raw.salary.min"),
        _ctx({"title": "Engineer"}),
    )
    assert not res.found
    assert res.raw_value is None
    assert res.source_path == "raw.salary.min"


def test_missing_path_attribute_raises_validation_error() -> None:
    """jsonpath strategy without 'path' should be caught by config validation."""

    import pytest
    from pydantic import ValidationError

    # FieldStrategy itself allows path=None (since other strategies
    # don't need it). The extractor surfaces a runtime error instead.
    ext = JsonPathExtractor()
    res = ext.extract(
        FieldStrategy(strategy="jsonpath", path=None),
        _ctx({}),
    )
    assert not res.found
    assert res.error and "path" in res.error.lower()
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_extractor_jsonpath.py -v
```

Expected: FAIL with `ModuleNotFoundError: ...extractors.jsonpath`.

- [ ] **Step 3: Write the jsonpath extractor**

```python
# packages/normalization/src/jobfitengine_normalization/extractors/jsonpath.py
"""JSON path extractor.

Delegates to the ingestion package's restricted dot-path implementation
to avoid reimplementing equivalent logic. The path is rooted at the
envelope, so ``raw.title`` reaches ``envelope['raw']['title']``.
"""

from __future__ import annotations

from typing import Any

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class JsonPathExtractor:
    name = "jsonpath"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(
                found=False, strategy=self.name,
                error="jsonpath strategy requires 'path'",
            )
        value: Any = _extract_path(ctx.envelope, spec.path)
        return ExtractionResult(
            found=value is not None,
            raw_value=value,
            source_path=spec.path,
            strategy=self.name,
        )
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_extractor_jsonpath.py -v
```

Expected: PASS — 4 tests.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/jsonpath.py \
        packages/normalization/tests/test_extractor_jsonpath.py
git commit -m "Normalization (M8): jsonpath extractor (delegates to ingestion mapping)."
```

---

## Task 9: `regex` + `literal` + `heuristic` + `llm` (stub) extractors

Three small extractors and one explicit stub. Single task because each is < 20 lines and they share the same test pattern.

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/regex.py`
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/literal.py`
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/heuristic.py`
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/llm.py`
- Create: `packages/normalization/tests/test_extractor_regex.py`
- Create: `packages/normalization/tests/test_extractor_literal.py`
- Create: `packages/normalization/tests/test_extractor_heuristic.py`
- Create: `packages/normalization/tests/test_extractor_llm_stub.py`

- [ ] **Step 1: Write the failing tests**

```python
# packages/normalization/tests/test_extractor_regex.py
from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.regex import RegexExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_extracts_first_match() -> None:
    ext = RegexExtractor()
    res = ext.extract(
        FieldStrategy(strategy="regex", path="raw.body_text",
                      pattern=r"€\s*([\d.,]+)\s*/\s*u"),
        _ctx({"body_text": "Een loon vanaf €18,68/u + 11% ploegenpremie."}),
    )
    assert res.found
    assert res.raw_value == "18,68"
    assert "regex:" in (res.source_path or "")


def test_no_match_not_found() -> None:
    ext = RegexExtractor()
    res = ext.extract(
        FieldStrategy(strategy="regex", path="raw.body_text", pattern=r"\$\d+"),
        _ctx({"body_text": "no salary here"}),
    )
    assert not res.found and res.raw_value is None


def test_missing_pattern_returns_error() -> None:
    ext = RegexExtractor()
    res = ext.extract(
        FieldStrategy(strategy="regex", path="raw.body_text"),
        _ctx({"body_text": "x"}),
    )
    assert not res.found and res.error and "pattern" in res.error.lower()
```

```python
# packages/normalization/tests/test_extractor_literal.py
from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.literal import LiteralExtractor


def test_returns_configured_value() -> None:
    ext = LiteralExtractor()
    res = ext.extract(
        FieldStrategy(strategy="literal", value="full_time"),
        ExtractorContext(raw={}, envelope={}),
    )
    assert res.found and res.raw_value == "full_time"
    assert res.source_path == "<literal>"


def test_none_value_is_still_found() -> None:
    """A literal None is a real value (e.g., 'this portal never sets X')."""
    ext = LiteralExtractor()
    res = ext.extract(
        FieldStrategy(strategy="literal", value=None),
        ExtractorContext(raw={}, envelope={}),
    )
    assert res.found and res.raw_value is None
```

```python
# packages/normalization/tests/test_extractor_heuristic.py
from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.heuristic import HeuristicExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_first_email() -> None:
    ext = HeuristicExtractor()
    res = ext.extract(
        FieldStrategy(strategy="heuristic", path="raw.body_text",
                      value="first_email"),
        _ctx({"body_text": "Contact us at jobs@example.com or hello@x.io"}),
    )
    assert res.found and res.raw_value == "jobs@example.com"


def test_first_external_url() -> None:
    ext = HeuristicExtractor()
    res = ext.extract(
        FieldStrategy(strategy="heuristic", path="raw.body_text",
                      value="first_url"),
        _ctx({"body_text": "Apply: https://x.com/apply now"}),
    )
    assert res.found and res.raw_value == "https://x.com/apply"


def test_unknown_heuristic_returns_error() -> None:
    ext = HeuristicExtractor()
    res = ext.extract(
        FieldStrategy(strategy="heuristic", path="raw.body_text", value="psychic"),
        _ctx({"body_text": "anything"}),
    )
    assert not res.found and res.error and "psychic" in res.error
```

```python
# packages/normalization/tests/test_extractor_llm_stub.py
from __future__ import annotations

import pytest

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.llm import LLMExtractor


def test_llm_stub_raises_not_implemented() -> None:
    ext = LLMExtractor()
    res = ext.extract(
        FieldStrategy(strategy="llm", prompt="extract_salary"),
        ExtractorContext(raw={}, envelope={}),
    )
    assert not res.found
    assert res.error and "llm" in res.error.lower()
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
cd packages/normalization && python -m pytest tests/test_extractor_regex.py tests/test_extractor_literal.py tests/test_extractor_heuristic.py tests/test_extractor_llm_stub.py -v
```

Expected: FAIL (4 module-not-found errors).

- [ ] **Step 3: Write the four extractors**

```python
# packages/normalization/src/jobfitengine_normalization/extractors/regex.py
"""Regex extractor: matches against a string field, returns the first group (or whole match)."""

from __future__ import annotations

import re

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class RegexExtractor:
    name = "regex"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.pattern:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="regex strategy requires 'pattern'")
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="regex strategy requires 'path' to the source string")
        haystack = _extract_path(ctx.envelope, spec.path)
        if not isinstance(haystack, str):
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=spec.path,
                                    error=f"path {spec.path!r} did not resolve to a string")
        match = re.search(spec.pattern, haystack)
        if not match:
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=f"regex:{spec.pattern} on {spec.path}")
        value = match.group(1) if match.groups() else match.group(0)
        return ExtractionResult(
            found=True, raw_value=value, strategy=self.name,
            source_path=f"regex:{spec.pattern} on {spec.path}",
        )
```

```python
# packages/normalization/src/jobfitengine_normalization/extractors/literal.py
"""Literal extractor: returns the configured value verbatim."""

from __future__ import annotations

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class LiteralExtractor:
    name = "literal"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:  # noqa: ARG002
        return ExtractionResult(
            found=True, raw_value=spec.value, strategy=self.name,
            source_path="<literal>",
        )
```

```python
# packages/normalization/src/jobfitengine_normalization/extractors/heuristic.py
"""Heuristic extractor: deterministic rules like ``first_email`` / ``first_url``.

Add new heuristic identifiers by registering them in ``_HEURISTICS``.
Each callable takes the haystack string and returns ``str | None``.
"""

from __future__ import annotations

import re
from collections.abc import Callable

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext

_EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
_URL_RE = re.compile(r"https?://[^\s)\"']+")


def _first_email(haystack: str) -> str | None:
    m = _EMAIL_RE.search(haystack)
    return m.group(0) if m else None


def _first_url(haystack: str) -> str | None:
    m = _URL_RE.search(haystack)
    return m.group(0) if m else None


_HEURISTICS: dict[str, Callable[[str], str | None]] = {
    "first_email": _first_email,
    "first_url": _first_url,
}


class HeuristicExtractor:
    name = "heuristic"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        heuristic_id = spec.value
        if not isinstance(heuristic_id, str) or heuristic_id not in _HEURISTICS:
            return ExtractionResult(
                found=False, strategy=self.name,
                error=f"unknown heuristic {heuristic_id!r}; allowed: {sorted(_HEURISTICS)}",
            )
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="heuristic strategy requires 'path'")
        haystack = _extract_path(ctx.envelope, spec.path)
        if not isinstance(haystack, str):
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=spec.path,
                                    error=f"path {spec.path!r} did not resolve to a string")
        value = _HEURISTICS[heuristic_id](haystack)
        return ExtractionResult(
            found=value is not None, raw_value=value, strategy=self.name,
            source_path=f"heuristic:{heuristic_id} on {spec.path}",
        )
```

```python
# packages/normalization/src/jobfitengine_normalization/extractors/llm.py
"""LLM extractor stub.

LLM fallback is explicitly deferred from the MVP. The class exists so
that ``llm`` strategies in portal configs validate, but calling
``extract`` returns ``found=False`` with a clear error so the pipeline
can fall through to the next strategy.

When the LLM gateway lands, replace this with a real implementation
behind ``packages/ai/llm_gateway``.
"""

from __future__ import annotations

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class LLMExtractor:
    name = "llm"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:  # noqa: ARG002
        return ExtractionResult(
            found=False, strategy=self.name,
            error="LLM extractor is not implemented in the MVP; fall through to next strategy",
        )
```

- [ ] **Step 4: Run the tests to verify they pass**

```bash
cd packages/normalization && python -m pytest tests/test_extractor_regex.py tests/test_extractor_literal.py tests/test_extractor_heuristic.py tests/test_extractor_llm_stub.py -v
```

Expected: PASS — 9 tests across the four files.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/regex.py \
        packages/normalization/src/jobfitengine_normalization/extractors/literal.py \
        packages/normalization/src/jobfitengine_normalization/extractors/heuristic.py \
        packages/normalization/src/jobfitengine_normalization/extractors/llm.py \
        packages/normalization/tests/test_extractor_regex.py \
        packages/normalization/tests/test_extractor_literal.py \
        packages/normalization/tests/test_extractor_heuristic.py \
        packages/normalization/tests/test_extractor_llm_stub.py
git commit -m "Normalization (M9): regex/literal/heuristic extractors + LLM stub."
```

---

## Task 10: `html_to_markdown` + `css_selector` extractors

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py`
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/css_selector.py`
- Create: `packages/normalization/tests/test_extractor_html_to_markdown.py`
- Create: `packages/normalization/tests/test_extractor_css_selector.py`

- [ ] **Step 1: Write the failing tests**

```python
# packages/normalization/tests/test_extractor_html_to_markdown.py
from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.html_to_markdown import HtmlToMarkdownExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_converts_basic_html() -> None:
    ext = HtmlToMarkdownExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_markdown", path="raw.description_html"),
        _ctx({"description_html": "<h3>About</h3><ul><li>fast</li><li>fun</li></ul>"}),
    )
    assert res.found
    assert "About" in res.raw_value
    assert "- fast" in res.raw_value or "* fast" in res.raw_value


def test_sanitizes_scripts_and_iframes() -> None:
    ext = HtmlToMarkdownExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_markdown", path="raw.description_html"),
        _ctx({"description_html": "<p>safe</p><script>alert(1)</script>"
                                 "<iframe src='x'></iframe>"}),
    )
    assert res.found
    assert "alert" not in res.raw_value
    assert "iframe" not in res.raw_value


def test_collapses_whitespace_and_decodes_entities() -> None:
    ext = HtmlToMarkdownExtractor()
    res = ext.extract(
        FieldStrategy(strategy="html_to_markdown", path="raw.description_html"),
        _ctx({"description_html": "<p>hello&nbsp;world\n\n\n  extra</p>"}),
    )
    assert res.found
    assert "hello world" in res.raw_value
    assert "\n\n\n" not in res.raw_value
```

```python
# packages/normalization/tests/test_extractor_css_selector.py
from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.css_selector import CssSelectorExtractor


def _ctx(html: str) -> ExtractorContext:
    raw = {"body_html": html}
    return ExtractorContext(raw=raw, envelope={"raw": raw})


def test_selects_text() -> None:
    ext = CssSelectorExtractor()
    res = ext.extract(
        FieldStrategy(strategy="css_selector",
                      path="raw.body_html", value="li.location#text"),
        _ctx('<ul><li class="location">9000 - Gand</li></ul>'),
    )
    assert res.found and res.raw_value.strip() == "9000 - Gand"


def test_selects_attribute() -> None:
    ext = CssSelectorExtractor()
    res = ext.extract(
        FieldStrategy(strategy="css_selector",
                      path="raw.body_html", value="a.apply#attr:href"),
        _ctx('<a class="apply" href="https://x/apply">Apply</a>'),
    )
    assert res.found and res.raw_value == "https://x/apply"


def test_no_match() -> None:
    ext = CssSelectorExtractor()
    res = ext.extract(
        FieldStrategy(strategy="css_selector",
                      path="raw.body_html", value=".missing#text"),
        _ctx("<p>nothing here</p>"),
    )
    assert not res.found and res.raw_value is None
```

- [ ] **Step 2: Run to verify they fail**

```bash
cd packages/normalization && python -m pytest tests/test_extractor_html_to_markdown.py tests/test_extractor_css_selector.py -v
```

Expected: FAIL (module not found).

- [ ] **Step 3: Write `html_to_markdown.py`**

```python
# packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py
"""HTML → markdown extractor.

Sanitizes the HTML first (drops <script>/<style>/<iframe>, strips event
handlers), then converts to markdown via ``markdownify``, then collapses
whitespace. Output is intended for the ``description_markdown`` column.
"""

from __future__ import annotations

import re

import bleach
from markdownify import markdownify as _md

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext

_ALLOWED_TAGS = [
    "p", "br", "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "strong", "em", "b", "i", "u", "code", "pre", "blockquote", "a",
    "table", "thead", "tbody", "tr", "th", "td", "img",
]
_ALLOWED_ATTRS = {"a": ["href", "title"], "img": ["src", "alt", "title"]}
_WHITESPACE_RE = re.compile(r"[ \t]+\n")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def _clean(html: str) -> str:
    sanitized = bleach.clean(
        html, tags=_ALLOWED_TAGS, attributes=_ALLOWED_ATTRS, strip=True,
    )
    md = _md(sanitized, heading_style="ATX")
    md = _WHITESPACE_RE.sub("\n", md)
    md = _BLANK_LINES_RE.sub("\n\n", md)
    return md.strip()


class HtmlToMarkdownExtractor:
    name = "html_to_markdown"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="html_to_markdown strategy requires 'path'")
        html = _extract_path(ctx.envelope, spec.path)
        if not isinstance(html, str) or not html.strip():
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        return ExtractionResult(
            found=True, raw_value=_clean(html), strategy=self.name,
            source_path=f"html_to_markdown:{spec.path}",
        )
```

- [ ] **Step 4: Write `css_selector.py`**

```python
# packages/normalization/src/jobfitengine_normalization/extractors/css_selector.py
"""CSS selector extractor.

The ``value`` field encodes ``selector#mode`` (mirroring the convention
used by the ingestion HTML scraper):

  ``li.location#text``       → text() of the first match
  ``a.apply#attr:href``      → href attribute of the first match
  ``ul.locations#texts``     → list of text() across all matches
"""

from __future__ import annotations

from bs4 import BeautifulSoup

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class CssSelectorExtractor:
    name = "css_selector"

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path or not isinstance(spec.value, str):
            return ExtractionResult(
                found=False, strategy=self.name,
                error="css_selector strategy requires 'path' (to HTML) and 'value' "
                      "(selector#mode)",
            )
        if "#" not in spec.value:
            return ExtractionResult(
                found=False, strategy=self.name,
                error=f"css_selector value {spec.value!r} must include '#mode' "
                      "(e.g. '.x#text' or '.x#attr:href')",
            )
        selector, mode = spec.value.rsplit("#", 1)
        html = _extract_path(ctx.envelope, spec.path)
        if not isinstance(html, str):
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)

        soup = BeautifulSoup(html, "lxml")
        if mode == "texts":
            matches = soup.select(selector)
            if not matches:
                return ExtractionResult(found=False, strategy=self.name,
                                        source_path=f"css:{spec.value} on {spec.path}")
            return ExtractionResult(
                found=True, raw_value=[m.get_text(" ", strip=True) for m in matches],
                strategy=self.name,
                source_path=f"css:{spec.value} on {spec.path}",
            )
        match = soup.select_one(selector)
        if match is None:
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=f"css:{spec.value} on {spec.path}")
        if mode == "text":
            value: object = match.get_text(" ", strip=True)
        elif mode.startswith("attr:"):
            attr = mode.split(":", 1)[1]
            value = match.get(attr)
            if value is None:
                return ExtractionResult(found=False, strategy=self.name,
                                        source_path=f"css:{spec.value} on {spec.path}")
        elif mode == "html":
            value = match.decode_contents()
        else:
            return ExtractionResult(found=False, strategy=self.name,
                                    error=f"unknown css mode {mode!r}")
        return ExtractionResult(
            found=True, raw_value=value, strategy=self.name,
            source_path=f"css:{spec.value} on {spec.path}",
        )
```

- [ ] **Step 5: Run the tests to verify they pass**

```bash
cd packages/normalization && python -m pytest tests/test_extractor_html_to_markdown.py tests/test_extractor_css_selector.py -v
```

Expected: PASS — 6 tests.

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/html_to_markdown.py \
        packages/normalization/src/jobfitengine_normalization/extractors/css_selector.py \
        packages/normalization/tests/test_extractor_html_to_markdown.py \
        packages/normalization/tests/test_extractor_css_selector.py
git commit -m "Normalization (M10): html_to_markdown + css_selector extractors."
```

---

## Task 11: `enum_mapping` extractor (with fuzzy matching)

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py`
- Create: `packages/normalization/tests/test_extractor_enum_mapping.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/normalization/tests/test_extractor_enum_mapping.py
from __future__ import annotations

from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.extractors import ExtractorContext
from jobfitengine_normalization.extractors.enum_mapping import EnumMappingExtractor


def _ctx(raw: dict) -> ExtractorContext:
    return ExtractorContext(raw=raw, envelope={"raw": raw})


_REMOTE_MAPPINGS = {
    "TELECOMMUTE": "remote",
    "REMOTE": "remote",
    "hybrid work": "hybrid",
    "home office": "hybrid",
    "onsite": "onsite",
}


def test_exact_match() -> None:
    ext = EnumMappingExtractor(mappings=_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.job_location_type"),
        _ctx({"job_location_type": "TELECOMMUTE"}),
    )
    assert res.found and res.raw_value == "remote"


def test_case_insensitive_match() -> None:
    ext = EnumMappingExtractor(mappings=_REMOTE_MAPPINGS)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "telecommute"}),
    )
    assert res.found and res.raw_value == "remote"


def test_fuzzy_match_when_enabled() -> None:
    ext = EnumMappingExtractor(mappings=_REMOTE_MAPPINGS, fuzzy_threshold=85)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "hybrid-work"}),  # "hybrid work" mapping with hyphen
    )
    assert res.found and res.raw_value == "hybrid"


def test_no_match_returns_not_found() -> None:
    ext = EnumMappingExtractor(mappings=_REMOTE_MAPPINGS, fuzzy_threshold=99)
    res = ext.extract(
        FieldStrategy(strategy="enum_mapping", path="raw.kind"),
        _ctx({"kind": "potato"}),
    )
    assert not res.found and res.raw_value is None
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_extractor_enum_mapping.py -v
```

Expected: FAIL (module not found).

- [ ] **Step 3: Write the extractor**

```python
# packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py
"""Enum-mapping extractor: maps source-specific strings into canonical enum values.

Mappings come from the per-portal config (``enum_mappings.<field>:
{source_value: canonical_value}``). The extractor is instantiated *with*
the relevant mappings per field — the pipeline builds one instance per
target field.

Matching is case-insensitive with optional fuzzy fallback via rapidfuzz.
"""

from __future__ import annotations

from rapidfuzz import fuzz, process

from jobfitengine_ingestion.mapping import extract as _extract_path

from ..config import FieldStrategy
from .base import ExtractionResult, ExtractorContext


class EnumMappingExtractor:
    name = "enum_mapping"

    def __init__(self, mappings: dict[str, str], fuzzy_threshold: int = 90) -> None:
        # Pre-lowercased lookup, plus a parallel list for fuzzy matching.
        self._exact = {src.lower(): canonical for src, canonical in mappings.items()}
        self._choices = list(self._exact.keys())
        self._fuzzy_threshold = fuzzy_threshold

    def extract(self, spec: FieldStrategy, ctx: ExtractorContext) -> ExtractionResult:
        if not spec.path:
            return ExtractionResult(found=False, strategy=self.name,
                                    error="enum_mapping strategy requires 'path'")
        raw = _extract_path(ctx.envelope, spec.path)
        if raw is None:
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        if not isinstance(raw, str):
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path,
                                    error=f"enum_mapping expects str at {spec.path!r}, "
                                          f"got {type(raw).__name__}")

        candidate = raw.strip().lower()
        if candidate in self._exact:
            return ExtractionResult(
                found=True, raw_value=self._exact[candidate], strategy=self.name,
                source_path=f"enum_mapping[exact]:{spec.path}",
            )
        if not self._choices:
            return ExtractionResult(found=False, strategy=self.name, source_path=spec.path)
        match = process.extractOne(candidate, self._choices, scorer=fuzz.ratio)
        if match is None or match[1] < self._fuzzy_threshold:
            return ExtractionResult(found=False, strategy=self.name,
                                    source_path=f"enum_mapping:{spec.path}")
        return ExtractionResult(
            found=True, raw_value=self._exact[match[0]], strategy=self.name,
            source_path=f"enum_mapping[fuzzy:{match[1]}]:{spec.path}",
        )
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_extractor_enum_mapping.py -v
```

Expected: PASS — 4 tests.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/extractors/enum_mapping.py \
        packages/normalization/tests/test_extractor_enum_mapping.py
git commit -m "Normalization (M11): enum_mapping extractor with rapidfuzz fallback."
```

---

## Task 12: Transformers (`string_cleanup`, `url_normalize`) + `fingerprint`

Three small deterministic utilities. Single task.

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/transformers/__init__.py`
- Create: `packages/normalization/src/jobfitengine_normalization/transformers/string_cleanup.py`
- Create: `packages/normalization/src/jobfitengine_normalization/transformers/url_normalize.py`
- Create: `packages/normalization/src/jobfitengine_normalization/fingerprint.py`
- Create: `packages/normalization/tests/test_transformer_string_cleanup.py`
- Create: `packages/normalization/tests/test_transformer_url_normalize.py`
- Create: `packages/normalization/tests/test_fingerprint.py`

- [ ] **Step 1: Write the failing tests**

```python
# packages/normalization/tests/test_transformer_string_cleanup.py
from jobfitengine_normalization.transformers.string_cleanup import clean_string


def test_trims_and_collapses() -> None:
    assert clean_string("  hello   world  ") == "hello world"


def test_normalizes_line_breaks() -> None:
    assert clean_string("line1\r\nline2\rline3") == "line1\nline2\nline3"


def test_strips_invisible_characters() -> None:
    # zero-width space + BOM
    assert clean_string("hi​ there﻿") == "hi there"


def test_none_passthrough() -> None:
    assert clean_string(None) is None


def test_collapses_runs_of_blank_lines() -> None:
    assert clean_string("a\n\n\n\nb") == "a\n\nb"
```

```python
# packages/normalization/tests/test_transformer_url_normalize.py
from jobfitengine_normalization.transformers.url_normalize import normalize_url


def test_strips_tracking_params() -> None:
    got = normalize_url("https://Example.COM/Jobs/?utm_source=x&id=42&gclid=y")
    assert got == "https://example.com/Jobs/?id=42"


def test_none_passthrough() -> None:
    assert normalize_url(None) is None


def test_invalid_url_returns_original() -> None:
    # We don't try to repair garbage; pass through unchanged.
    assert normalize_url("not a url") == "not a url"
```

```python
# packages/normalization/tests/test_fingerprint.py
from jobfitengine_normalization.fingerprint import compute_fingerprint


def test_fingerprint_is_deterministic() -> None:
    a = compute_fingerprint(
        title="Senior Engineer", company_name="Palantir",
        primary_country="US", primary_city="Seattle",
        salary_min=120000, salary_max=180000, salary_currency="USD",
    )
    b = compute_fingerprint(
        title="Senior Engineer", company_name="Palantir",
        primary_country="US", primary_city="Seattle",
        salary_min=120000, salary_max=180000, salary_currency="USD",
    )
    assert a == b
    assert a.startswith("sha256:")


def test_fingerprint_changes_with_inputs() -> None:
    a = compute_fingerprint(title="A", company_name="X")
    b = compute_fingerprint(title="B", company_name="X")
    assert a != b


def test_fingerprint_normalizes_case_and_whitespace() -> None:
    a = compute_fingerprint(title="Senior Engineer", company_name="Palantir")
    b = compute_fingerprint(title="  senior   engineer  ", company_name="PALANTIR")
    assert a == b
```

- [ ] **Step 2: Run to verify they fail**

```bash
cd packages/normalization && python -m pytest tests/test_transformer_string_cleanup.py tests/test_transformer_url_normalize.py tests/test_fingerprint.py -v
```

Expected: FAIL (module not found).

- [ ] **Step 3: Write the modules**

```python
# packages/normalization/src/jobfitengine_normalization/transformers/__init__.py
from .string_cleanup import clean_string
from .url_normalize import normalize_url

__all__ = ["clean_string", "normalize_url"]
```

```python
# packages/normalization/src/jobfitengine_normalization/transformers/string_cleanup.py
"""String cleanup transformer: deterministic whitespace + invisible-char removal."""

from __future__ import annotations

import re
import unicodedata

# Match common invisible characters: ZWSP, ZWNJ, ZWJ, BOM, soft hyphen, NBSP variants.
_INVISIBLE_RE = re.compile(
    "[​‌‍﻿­]"
)
_INLINE_WS_RE = re.compile(r"[ \t ]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")


def clean_string(value: str | None) -> str | None:
    if value is None:
        return None
    text = unicodedata.normalize("NFC", value)
    text = _INVISIBLE_RE.sub("", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = "\n".join(_INLINE_WS_RE.sub(" ", line).strip() for line in text.split("\n"))
    text = _BLANK_LINES_RE.sub("\n\n", text)
    return text.strip()
```

```python
# packages/normalization/src/jobfitengine_normalization/transformers/url_normalize.py
"""URL normalization transformer.

Delegates to the ingestion package's canonicalisation so listing URLs we
store match the ones already in ``source_listing_refs.canonical_url``.
"""

from __future__ import annotations

from urllib.parse import urlparse

from jobfitengine_ingestion.urls import canonicalize_url


def normalize_url(value: str | None) -> str | None:
    if value is None:
        return None
    parsed = urlparse(value)
    if not parsed.scheme or not parsed.netloc:
        return value
    return canonicalize_url(value)
```

```python
# packages/normalization/src/jobfitengine_normalization/fingerprint.py
"""Compute a stable sha256 fingerprint over the cross-portal identity fields.

The fingerprint is *not* the same as the upstream ``content_hash`` (which
covers the raw scrape). It's intended for future cross-portal dedup,
which is why we normalize case + whitespace before hashing.
"""

from __future__ import annotations

import hashlib
import re
from decimal import Decimal
from typing import Any


def _norm(s: Any) -> str:
    if s is None:
        return ""
    if isinstance(s, Decimal):
        return format(s.normalize(), "f")
    text = str(s).strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


def compute_fingerprint(  # noqa: PLR0913
    *,
    title: str | None = None,
    company_name: str | None = None,
    primary_country: str | None = None,
    primary_city: str | None = None,
    salary_min: Decimal | int | None = None,
    salary_max: Decimal | int | None = None,
    salary_currency: str | None = None,
) -> str:
    parts = [
        _norm(title), _norm(company_name),
        _norm(primary_country), _norm(primary_city),
        _norm(salary_min), _norm(salary_max), _norm(salary_currency),
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"
```

- [ ] **Step 4: Run to verify they pass**

```bash
cd packages/normalization && python -m pytest tests/test_transformer_string_cleanup.py tests/test_transformer_url_normalize.py tests/test_fingerprint.py -v
```

Expected: PASS — 11 tests.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/transformers/ \
        packages/normalization/src/jobfitengine_normalization/fingerprint.py \
        packages/normalization/tests/test_transformer_string_cleanup.py \
        packages/normalization/tests/test_transformer_url_normalize.py \
        packages/normalization/tests/test_fingerprint.py
git commit -m "Normalization (M12): string/url transformers + fingerprint helper."
```

---

## Task 13: Date normalizer (`normalizers/date.py`)

Handles every date format the seven portals produce: ISO 8601 ('2026-04-26T16:36:05+07:00'), RSS RFC 2822 ('Tue, 21 Apr 2026 08:16:20 GMT'), epoch milliseconds (Lever: 1776177179312), bare dates ('2026-05-06'), and "Créé le 16 mai 2026" (Actiris, French locale).

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/normalizers/__init__.py`
- Create: `packages/normalization/src/jobfitengine_normalization/normalizers/date.py`
- Create: `packages/normalization/tests/test_normalizer_date.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/normalization/tests/test_normalizer_date.py
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from jobfitengine_normalization.normalizers.date import normalize_date


def _utc(y: int, m: int, d: int, hh: int = 0, mm: int = 0, ss: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, ss, tzinfo=timezone.utc)


@pytest.mark.parametrize(
    "raw, expected",
    [
        # ISO 8601 with timezone
        ("2026-04-26T16:36:05+07:00", datetime(2026, 4, 26, 9, 36, 5, tzinfo=timezone.utc)),
        ("2025-12-09T23:05:26.540+00:00", datetime(2025, 12, 9, 23, 5, 26, 540000, tzinfo=timezone.utc)),
        # Bare ISO date
        ("2026-05-06", _utc(2026, 5, 6)),
        # RSS pubDate (RFC 2822)
        ("Tue, 21 Apr 2026 08:16:20 GMT", _utc(2026, 4, 21, 8, 16, 20)),
        ("Thu, 14 May 2026 08:08:08 +0000", _utc(2026, 5, 14, 8, 8, 8)),
        # Epoch milliseconds (Lever)
        (1776177179312, datetime(2026, 4, 14, 4, 32, 59, 312000, tzinfo=timezone.utc)),
        # int as string
        ("1776177179312", datetime(2026, 4, 14, 4, 32, 59, 312000, tzinfo=timezone.utc)),
    ],
)
def test_normalize_supported_formats(raw, expected) -> None:
    got = normalize_date(raw)
    assert got == expected
    assert got.tzinfo is timezone.utc


def test_french_locale_date() -> None:
    # "Créé le 16 mai 2026" — we accept several stripped variants of the locale prefix
    got = normalize_date("Créé le 16 mai 2026", locale_hint="fr")
    assert got == _utc(2026, 5, 16)


def test_unparseable_returns_none() -> None:
    assert normalize_date("circa Q2 2030") is None
    assert normalize_date(None) is None
    assert normalize_date("") is None
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_normalizer_date.py -v
```

Expected: FAIL (module not found).

- [ ] **Step 3: Write the date normalizer**

```python
# packages/normalization/src/jobfitengine_normalization/normalizers/__init__.py
from .date import normalize_date

__all__ = ["normalize_date"]
```

```python
# packages/normalization/src/jobfitengine_normalization/normalizers/date.py
"""Date normalizer: convert anything date-shaped to a UTC ``datetime``.

Supports ISO 8601, RFC 2822 (RSS pubDate), epoch milliseconds, bare
ISO dates, and a French-locale form for the Actiris portal.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from dateutil import parser as _dateutil

_FR_MONTHS = {
    "janvier": "January", "février": "February", "fevrier": "February",
    "mars": "March", "avril": "April", "mai": "May", "juin": "June",
    "juillet": "July", "août": "August", "aout": "August",
    "septembre": "September", "octobre": "October",
    "novembre": "November", "décembre": "December", "decembre": "December",
}
# Strip common French locale prefixes the date hides behind.
_FR_PREFIX_RE = re.compile(r"^\s*(?:cr[ée]{1,2}\s+le|publi[ée]\s+le)\s+", re.IGNORECASE)


def _coerce_epoch_ms(value: int) -> datetime:
    return datetime.fromtimestamp(value / 1000, tz=timezone.utc)


def _french_to_english(s: str) -> str:
    s = _FR_PREFIX_RE.sub("", s)
    for fr, en in _FR_MONTHS.items():
        s = re.sub(rf"\b{fr}\b", en, s, flags=re.IGNORECASE)
    return s


def normalize_date(value: object, *, locale_hint: str | None = None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, int):
        return _coerce_epoch_ms(value)
    if isinstance(value, str):
        s = value.strip()
        if not s:
            return None
        if s.lstrip("-").isdigit() and len(s) >= 12:
            try:
                return _coerce_epoch_ms(int(s))
            except (ValueError, OSError):
                return None
        if locale_hint == "fr":
            s = _french_to_english(s)
        try:
            parsed = _dateutil.parse(s, fuzzy=False)
        except (ValueError, OverflowError, TypeError):
            return None
        return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None
```

- [ ] **Step 4: Run to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_normalizer_date.py -v
```

Expected: PASS — 10 tests.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/normalizers/ \
        packages/normalization/tests/test_normalizer_date.py
git commit -m "Normalization (M13): date normalizer (ISO/RFC2822/epoch-ms/FR locale)."
```

---

## Task 14: Salary normalizer (`normalizers/salary.py`)

Handles Ashby's structured `compensation.compensationTiers[]`, regex-extracted hourly wages (Actiris "€18,68/u"), and "$120K – $165K" summaries.

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/normalizers/salary.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/normalizers/__init__.py` (export `normalize_salary`)
- Create: `packages/normalization/tests/test_normalizer_salary.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/normalization/tests/test_normalizer_salary.py
from __future__ import annotations

from decimal import Decimal

from jobfitengine_normalization.enums import SalaryPeriod
from jobfitengine_normalization.normalizers.salary import (
    NormalizedSalary,
    normalize_salary_from_ashby_compensation,
    normalize_salary_from_regex,
)


def test_ashby_picks_primary_tier_and_preserves_full_tiers() -> None:
    comp = {
        "summaryComponents": [
            {"compensationType": "Salary", "interval": "1 YEAR",
             "currencyCode": "USD", "minValue": 120000, "maxValue": 165000},
            {"compensationType": "Equity", "interval": "1 YEAR",
             "currencyCode": None, "minValue": None, "maxValue": None},
            {"compensationType": "Commission", "interval": "1 YEAR",
             "currencyCode": "USD", "minValue": None, "maxValue": None},
        ],
        "compensationTiers": [
            {"title": "USA", "components": [
                {"compensationType": "Salary", "interval": "1 YEAR",
                 "currencyCode": "USD", "minValue": 120000, "maxValue": 165000},
            ]},
            {"title": "Canada", "components": [
                {"compensationType": "Salary", "interval": "1 YEAR",
                 "currencyCode": "CAD", "minValue": 132000, "maxValue": 181500},
            ]},
        ],
    }
    got = normalize_salary_from_ashby_compensation(comp)
    assert got.salary_min == Decimal("120000")
    assert got.salary_max == Decimal("165000")
    assert got.salary_currency == "USD"
    assert got.salary_period == SalaryPeriod.YEARLY
    assert got.salary_equity is True
    assert got.salary_commission is True
    assert got.salary_tiers_raw == comp["compensationTiers"]


def test_regex_extraction_hourly_eu_locale() -> None:
    got = normalize_salary_from_regex(
        raw_min="18,68", currency_symbol="€", period_hint="hourly",
    )
    assert got.salary_min == Decimal("18.68")
    assert got.salary_max is None
    assert got.salary_currency == "EUR"
    assert got.salary_period == SalaryPeriod.HOURLY


def test_regex_extraction_us_range_yearly() -> None:
    got = normalize_salary_from_regex(
        raw_min="120000", raw_max="165000",
        currency_symbol="$", period_hint="yearly",
    )
    assert got.salary_min == Decimal("120000")
    assert got.salary_max == Decimal("165000")
    assert got.salary_currency == "USD"
    assert got.salary_period == SalaryPeriod.YEARLY


def test_ashby_with_no_salary_component_returns_empty() -> None:
    got = normalize_salary_from_ashby_compensation({"summaryComponents": [], "compensationTiers": []})
    assert got == NormalizedSalary()
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_normalizer_salary.py -v
```

Expected: FAIL.

- [ ] **Step 3: Write the salary normalizer**

```python
# packages/normalization/src/jobfitengine_normalization/normalizers/salary.py
"""Salary normalizer.

Two entry points:

* ``normalize_salary_from_ashby_compensation`` — handles Ashby's
  nested ``compensation`` block with multi-currency tiers.
* ``normalize_salary_from_regex`` — handles raw min/max strings pulled
  out of free text by the regex extractor.

Output is a frozen dataclass that maps 1:1 to the flat salary_* columns
on ``job_versions`` plus the ``salary_tiers_raw`` JSONB.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from ..enums import SalaryPeriod

_CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY",
                     "₹": "INR", "C$": "CAD", "A$": "AUD", "CHF": "CHF"}
_PERIOD_HINTS = {
    "yearly": SalaryPeriod.YEARLY, "annual": SalaryPeriod.YEARLY,
    "year": SalaryPeriod.YEARLY, "1 year": SalaryPeriod.YEARLY,
    "monthly": SalaryPeriod.MONTHLY, "month": SalaryPeriod.MONTHLY,
    "weekly": SalaryPeriod.WEEKLY, "week": SalaryPeriod.WEEKLY,
    "daily": SalaryPeriod.DAILY, "day": SalaryPeriod.DAILY,
    "hourly": SalaryPeriod.HOURLY, "hour": SalaryPeriod.HOURLY, "/u": SalaryPeriod.HOURLY,
    "one_time": SalaryPeriod.ONE_TIME,
}


def _to_decimal(s: str | int | float | None) -> Decimal | None:
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return Decimal(str(s))
    text = s.strip().replace(" ", "")
    if not text:
        return None
    text = text.replace(",", ".") if text.count(",") == 1 and text.count(".") == 0 else text.replace(",", "")
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


@dataclass(frozen=True, slots=True)
class NormalizedSalary:
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    salary_equity: bool | None = None
    salary_commission: bool | None = None
    salary_tiers_raw: list[dict[str, Any]] | None = field(default=None, hash=False)


def _interval_to_period(interval: str | None) -> SalaryPeriod | None:
    if not interval:
        return None
    key = interval.strip().lower()
    return _PERIOD_HINTS.get(key) or _PERIOD_HINTS.get(key.replace(" ", "_"))


def normalize_salary_from_ashby_compensation(comp: dict[str, Any]) -> NormalizedSalary:
    tiers = comp.get("compensationTiers") or []
    summary = comp.get("summaryComponents") or []

    salary_summary = next(
        (c for c in summary if (c.get("compensationType") or "").lower() == "salary"),
        None,
    )
    has_equity = any((c.get("compensationType") or "").lower().startswith("equity") for c in summary)
    has_commission = any((c.get("compensationType") or "").lower() == "commission" for c in summary)

    if salary_summary:
        return NormalizedSalary(
            salary_min=_to_decimal(salary_summary.get("minValue")),
            salary_max=_to_decimal(salary_summary.get("maxValue")),
            salary_currency=(salary_summary.get("currencyCode") or "").upper() or None,
            salary_period=_interval_to_period(salary_summary.get("interval")),
            salary_equity=has_equity or None,
            salary_commission=has_commission or None,
            salary_tiers_raw=tiers or None,
        )
    return NormalizedSalary(
        salary_equity=has_equity or None,
        salary_commission=has_commission or None,
        salary_tiers_raw=tiers or None,
    )


def normalize_salary_from_regex(
    *,
    raw_min: str | None = None,
    raw_max: str | None = None,
    currency_symbol: str | None = None,
    currency_code: str | None = None,
    period_hint: str | None = None,
) -> NormalizedSalary:
    currency = (currency_code or "").upper() or _CURRENCY_SYMBOLS.get(currency_symbol or "")
    period = _PERIOD_HINTS.get((period_hint or "").lower()) if period_hint else None
    return NormalizedSalary(
        salary_min=_to_decimal(raw_min),
        salary_max=_to_decimal(raw_max),
        salary_currency=currency or None,
        salary_period=period,
    )
```

```python
# packages/normalization/src/jobfitengine_normalization/normalizers/__init__.py
from .date import normalize_date
from .salary import (
    NormalizedSalary,
    normalize_salary_from_ashby_compensation,
    normalize_salary_from_regex,
)

__all__ = [
    "normalize_date",
    "NormalizedSalary",
    "normalize_salary_from_ashby_compensation",
    "normalize_salary_from_regex",
]
```

- [ ] **Step 4: Run to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_normalizer_salary.py -v
```

Expected: PASS — 4 tests.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/normalizers/salary.py \
        packages/normalization/src/jobfitengine_normalization/normalizers/__init__.py \
        packages/normalization/tests/test_normalizer_salary.py
git commit -m "Normalization (M14): salary normalizer (Ashby tiers + regex extraction)."
```

---

## Task 15: Boolean + Location + Language normalizers

Three normalizers in one task. Each is independently testable.

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/normalizers/boolean.py`
- Create: `packages/normalization/src/jobfitengine_normalization/normalizers/location.py`
- Create: `packages/normalization/src/jobfitengine_normalization/normalizers/language.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/normalizers/__init__.py` (export new helpers)
- Create: `packages/normalization/tests/test_normalizer_boolean.py`
- Create: `packages/normalization/tests/test_normalizer_location.py`
- Create: `packages/normalization/tests/test_normalizer_language.py`

- [ ] **Step 1: Write the failing tests**

```python
# packages/normalization/tests/test_normalizer_boolean.py
import pytest

from jobfitengine_normalization.normalizers.boolean import normalize_boolean


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("true", True), ("True", True), ("YES", True), ("y", True), ("1", True),
        ("enabled", True), ("on", True), ("offered", True),
        ("false", False), ("no", False), ("0", False), ("disabled", False),
        ("off", False), ("not_offered", False),
        (True, True), (False, False),
        (1, True), (0, False),
        (None, None), ("maybe", None), ("", None),
    ],
)
def test_normalize_boolean(raw, expected) -> None:
    assert normalize_boolean(raw) is expected
```

```python
# packages/normalization/tests/test_normalizer_location.py
from __future__ import annotations

from jobfitengine_normalization.contracts import NormalizedLocation
from jobfitengine_normalization.normalizers.location import normalize_locations


def test_anywhere_in_world() -> None:
    locs = normalize_locations("Anywhere in the World")
    assert len(locs) == 1
    loc = locs[0]
    assert loc.country_iso2 is None and loc.city is None and loc.is_primary is True


def test_us_city_state() -> None:
    locs = normalize_locations("Seattle, WA")
    assert len(locs) == 1
    assert locs[0].country_iso2 == "US"
    assert locs[0].region == "WA"
    assert locs[0].city == "Seattle"


def test_multi_country_remotive() -> None:
    locs = normalize_locations("Brazil, Colombia, Philippines")
    assert {l.country_iso2 for l in locs} == {"BR", "CO", "PH"}
    assert sum(1 for l in locs if l.is_primary) == 1


def test_remote_us_prefix() -> None:
    locs = normalize_locations("Remote - US")
    assert len(locs) == 1
    assert locs[0].country_iso2 == "US"
    assert locs[0].is_primary is True


def test_actiris_be() -> None:
    locs = normalize_locations("9000 - Gand", country_hint="BE")
    assert locs[0].country_iso2 == "BE"
    assert locs[0].city == "Gand"


def test_none_returns_empty() -> None:
    assert normalize_locations(None) == []
    assert normalize_locations("") == []
```

```python
# packages/normalization/tests/test_normalizer_language.py
from __future__ import annotations

from jobfitengine_normalization.enums import CefrLevel, LanguageRequirement
from jobfitengine_normalization.normalizers.language import parse_actiris_languages_html


def test_actiris_two_languages_with_cefr_breakdown() -> None:
    html = """
    <ul class="cl-no-padding">
      <li>
        <h4>Néérlandais (atout)</h4>
        <ul>
          <li>Comprendre : Expérimenté - (C1)</li>
          <li>Écrire : Expérimenté - (C1)</li>
          <li>Lire : Expérimenté - (C1)</li>
          <li>Parler : Expérimenté - (C1)</li>
        </ul>
      </li>
      <li>
        <h4>Anglais (atout)</h4>
        <ul>
          <li>Comprendre : Expérimenté - (C1)</li>
          <li>Écrire : Expérimenté - (B2)</li>
          <li>Lire : Expérimenté - (C1)</li>
          <li>Parler : Expérimenté - (C1)</li>
        </ul>
      </li>
    </ul>
    """
    langs = parse_actiris_languages_html(html)
    assert len(langs) == 2
    nl = next(l for l in langs if l.language_iso639_1 == "nl")
    assert nl.level == CefrLevel.C1
    assert nl.requirement == LanguageRequirement.PREFERRED  # "(atout)"
    assert nl.skills_breakdown == {"understand": "c1", "write": "c1", "read": "c1", "speak": "c1"}

    en = next(l for l in langs if l.language_iso639_1 == "en")
    assert en.skills_breakdown == {"understand": "c1", "write": "b2", "read": "c1", "speak": "c1"}
    # overall level = min across the four skills => B2
    assert en.level == CefrLevel.B2


def test_empty_html_returns_empty() -> None:
    assert parse_actiris_languages_html("") == []
    assert parse_actiris_languages_html(None) == []
```

- [ ] **Step 2: Run to verify they fail**

```bash
cd packages/normalization && python -m pytest tests/test_normalizer_boolean.py tests/test_normalizer_location.py tests/test_normalizer_language.py -v
```

Expected: FAIL (module not found).

- [ ] **Step 3: Write the boolean normalizer**

```python
# packages/normalization/src/jobfitengine_normalization/normalizers/boolean.py
"""Boolean normalizer: maps loose source strings to True / False / None."""

from __future__ import annotations

_TRUE = {"true", "yes", "y", "1", "on", "enabled", "offered", "available"}
_FALSE = {"false", "no", "n", "0", "off", "disabled", "not_offered", "unavailable"}


def normalize_boolean(value: object) -> bool | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in _TRUE:
            return True
        if v in _FALSE:
            return False
    return None
```

- [ ] **Step 4: Write the location normalizer**

```python
# packages/normalization/src/jobfitengine_normalization/normalizers/location.py
"""Location normalizer: parse free-text location strings to ``NormalizedLocation`` rows.

Handles:

* "Anywhere in the World" / "Worldwide" / "Remote" → single row, all geo NULL.
* "City, ST" → US heuristic (ST is a 2-letter state code).
* "Country1, Country2, Country3" → one row per country (Remotive style).
* "Remote - US" → one row with country_iso2 inferred.
* "9000 - Gand" (Actiris) → city with country from ``country_hint``.
"""

from __future__ import annotations

import re

import pycountry

from ..contracts import NormalizedLocation

_US_STATES = {
    "AL","AK","AZ","AR","CA","CO","CT","DE","FL","GA","HI","ID","IL","IN","IA","KS",
    "KY","LA","ME","MD","MA","MI","MN","MS","MO","MT","NE","NV","NH","NJ","NM","NY",
    "NC","ND","OH","OK","OR","PA","RI","SC","SD","TN","TX","UT","VT","VA","WA","WV","WI","WY","DC",
}
_ANYWHERE_RE = re.compile(
    r"^\s*(anywhere(?:\s+in\s+the\s+world)?|worldwide|remote\s*-\s*worldwide|global)\s*$",
    re.IGNORECASE,
)
_REMOTE_PREFIX_RE = re.compile(r"^\s*remote(?:\s*-\s*|\s+)", re.IGNORECASE)
_POSTAL_PREFIX_RE = re.compile(r"^\s*\d{4,5}\s*[-–]\s*(.+)$")


def _lookup_country(name: str) -> str | None:
    try:
        country = pycountry.countries.lookup(name.strip())
    except LookupError:
        return None
    return country.alpha_2


def normalize_locations(
    raw: str | None, *, country_hint: str | None = None,
) -> list[NormalizedLocation]:
    if raw is None:
        return []
    text = raw.strip()
    if not text:
        return []

    if _ANYWHERE_RE.match(text):
        return [NormalizedLocation(raw_text=text, is_primary=True)]

    # "Remote - US" / "Remote, Berlin"
    remote_match = _REMOTE_PREFIX_RE.match(text)
    if remote_match:
        rest = text[remote_match.end():].strip()
        if not rest:
            return [NormalizedLocation(raw_text=text, is_primary=True)]
        country = _lookup_country(rest)
        return [NormalizedLocation(
            raw_text=text, country_iso2=country, is_primary=True,
        )]

    postal_match = _POSTAL_PREFIX_RE.match(text)
    if postal_match:
        city = postal_match.group(1).strip()
        return [NormalizedLocation(
            raw_text=text, country_iso2=country_hint, city=city, is_primary=True,
        )]

    parts = [p.strip() for p in text.split(",") if p.strip()]

    # "City, ST" with a 2-letter US state code as the second part
    if len(parts) == 2 and len(parts[1]) == 2 and parts[1].upper() in _US_STATES:
        return [NormalizedLocation(
            raw_text=text, country_iso2="US",
            region=parts[1].upper(), city=parts[0], is_primary=True,
        )]

    # Each part as a country lookup (Remotive-style multi-country list)
    locs: list[NormalizedLocation] = []
    for idx, part in enumerate(parts):
        country = _lookup_country(part)
        if country:
            locs.append(NormalizedLocation(
                raw_text=text if idx == 0 else part,
                country_iso2=country,
                is_primary=(idx == 0),
            ))

    if locs:
        return locs

    return [NormalizedLocation(raw_text=text, is_primary=True)]
```

- [ ] **Step 5: Write the language normalizer**

```python
# packages/normalization/src/jobfitengine_normalization/normalizers/language.py
"""Language normalizer.

The MVP only knows how to parse the Actiris CEFR block (the one portal
that exposes structured per-skill levels). Other portals leave
``job_languages`` empty; the LLM-enrichment iteration can backfill them.
"""

from __future__ import annotations

import re

from bs4 import BeautifulSoup

from ..contracts import NormalizedLanguage
from ..enums import CefrLevel, LanguageRequirement

_LANG_MAP = {
    # French names (Actiris)
    "français": "fr", "francais": "fr",
    "néérlandais": "nl", "neerlandais": "nl", "néerlandais": "nl",
    "anglais": "en", "allemand": "de", "espagnol": "es",
    "italien": "it", "portugais": "pt",
    # English fallbacks
    "french": "fr", "dutch": "nl", "english": "en", "german": "de",
    "spanish": "es", "italian": "it", "portuguese": "pt",
}
_SKILL_MAP = {
    "comprendre": "understand", "écrire": "write", "ecrire": "write",
    "lire": "read", "parler": "speak",
    "understand": "understand", "write": "write", "read": "read", "speak": "speak",
}
_CEFR_RE = re.compile(r"\b(A1|A2|B1|B2|C1|C2)\b", re.IGNORECASE)
_REQUIREMENT_HINT_RE = re.compile(r"\(([^)]+)\)")


def _min_cefr(levels: list[CefrLevel]) -> CefrLevel | None:
    order = [CefrLevel.A1, CefrLevel.A2, CefrLevel.B1, CefrLevel.B2, CefrLevel.C1, CefrLevel.C2]
    present = [l for l in order if l in levels]
    return present[0] if present else None


def _requirement_from_hint(hint: str) -> LanguageRequirement:
    h = hint.strip().lower()
    if h in {"atout", "préférable", "preferable", "preferred", "nice"}:
        return LanguageRequirement.PREFERRED
    if h in {"obligatoire", "required"}:
        return LanguageRequirement.REQUIRED
    return LanguageRequirement.NICE_TO_HAVE


def parse_actiris_languages_html(html: str | None) -> list[NormalizedLanguage]:
    if not html or not html.strip():
        return []
    soup = BeautifulSoup(html, "lxml")
    out: list[NormalizedLanguage] = []

    for h4 in soup.find_all("h4"):
        title = h4.get_text(" ", strip=True)
        # "Anglais (atout)" → name="anglais", hint="atout"
        hint_match = _REQUIREMENT_HINT_RE.search(title)
        hint = hint_match.group(1) if hint_match else ""
        name = _REQUIREMENT_HINT_RE.sub("", title).strip().lower()
        iso = _LANG_MAP.get(name)
        if not iso:
            continue
        skills_breakdown: dict[str, str] = {}
        sibling_ul = h4.find_next("ul")
        if sibling_ul is not None:
            for li in sibling_ul.find_all("li"):
                txt = li.get_text(" ", strip=True)
                parts = txt.split(":", 1)
                if len(parts) != 2:
                    continue
                skill_key = _SKILL_MAP.get(parts[0].strip().lower())
                cefr_match = _CEFR_RE.search(parts[1])
                if skill_key and cefr_match:
                    skills_breakdown[skill_key] = cefr_match.group(1).lower()
        levels = [CefrLevel(v) for v in skills_breakdown.values()]
        overall = _min_cefr(levels)
        out.append(NormalizedLanguage(
            language_iso639_1=iso,
            level=overall,
            requirement=_requirement_from_hint(hint),
            skills_breakdown=skills_breakdown or None,
            raw_text=title,
        ))
    return out
```

- [ ] **Step 6: Update normalizer package init**

```python
# packages/normalization/src/jobfitengine_normalization/normalizers/__init__.py
from .boolean import normalize_boolean
from .date import normalize_date
from .language import parse_actiris_languages_html
from .location import normalize_locations
from .salary import (
    NormalizedSalary,
    normalize_salary_from_ashby_compensation,
    normalize_salary_from_regex,
)

__all__ = [
    "normalize_boolean",
    "normalize_date",
    "parse_actiris_languages_html",
    "normalize_locations",
    "NormalizedSalary",
    "normalize_salary_from_ashby_compensation",
    "normalize_salary_from_regex",
]
```

- [ ] **Step 7: Run to verify they pass**

```bash
cd packages/normalization && python -m pytest tests/test_normalizer_boolean.py tests/test_normalizer_location.py tests/test_normalizer_language.py -v
```

Expected: PASS — ~24 tests total.

- [ ] **Step 8: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/normalizers/boolean.py \
        packages/normalization/src/jobfitengine_normalization/normalizers/location.py \
        packages/normalization/src/jobfitengine_normalization/normalizers/language.py \
        packages/normalization/src/jobfitengine_normalization/normalizers/__init__.py \
        packages/normalization/tests/test_normalizer_boolean.py \
        packages/normalization/tests/test_normalizer_location.py \
        packages/normalization/tests/test_normalizer_language.py
git commit -m "Normalization (M15): boolean/location/language normalizers."
```

---

## Task 16: Validators

Type, format, range, and enum validation helpers. They're thin wrappers around Pydantic — most validation is enforced by `NormalizedJobVersion` itself, but these expose per-field validation for the pipeline's per-field provenance tracking.

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/validators/__init__.py`
- Create: `packages/normalization/src/jobfitengine_normalization/validators/format_check.py`
- Create: `packages/normalization/src/jobfitengine_normalization/validators/range_check.py`
- Create: `packages/normalization/tests/test_validators.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/normalization/tests/test_validators.py
from __future__ import annotations

import pytest

from jobfitengine_normalization.validators import (
    is_iso_currency,
    is_iso_country,
    is_iso_language,
    is_valid_email,
    is_valid_url,
    salary_in_range,
)


@pytest.mark.parametrize("v, ok", [
    ("USD", True), ("EUR", True), ("usd", True),
    ("US", False), ("USDX", False), ("", False), (None, False),
])
def test_iso_currency(v, ok) -> None:
    assert is_iso_currency(v) is ok


@pytest.mark.parametrize("v, ok", [
    ("US", True), ("us", True), ("BE", True),
    ("USA", False), ("X", False), (None, False),
])
def test_iso_country(v, ok) -> None:
    assert is_iso_country(v) is ok


@pytest.mark.parametrize("v, ok", [
    ("en", True), ("FR", True),
    ("eng", False), ("xx", False), (None, False),
])
def test_iso_language(v, ok) -> None:
    assert is_iso_language(v) is ok


def test_valid_url() -> None:
    assert is_valid_url("https://x.com/apply") is True
    assert is_valid_url("not-a-url") is False
    assert is_valid_url(None) is False


def test_valid_email() -> None:
    assert is_valid_email("jobs@example.com") is True
    assert is_valid_email("not-an-email") is False


def test_salary_in_range() -> None:
    assert salary_in_range(0, 100_000) is True
    assert salary_in_range(50_000, 100_000) is True
    assert salary_in_range(150_000, 100_000) is False
    assert salary_in_range(-1, 100_000) is False
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_validators.py -v
```

Expected: FAIL.

- [ ] **Step 3: Write the validators**

```python
# packages/normalization/src/jobfitengine_normalization/validators/__init__.py
from .format_check import is_iso_country, is_iso_currency, is_iso_language, is_valid_email, is_valid_url
from .range_check import salary_in_range

__all__ = [
    "is_iso_country", "is_iso_currency", "is_iso_language",
    "is_valid_email", "is_valid_url",
    "salary_in_range",
]
```

```python
# packages/normalization/src/jobfitengine_normalization/validators/format_check.py
"""Format validation helpers used by the pipeline before persisting."""

from __future__ import annotations

import re
from urllib.parse import urlparse

import pycountry

_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")


def is_iso_currency(v: str | None) -> bool:
    if not v or len(v) != 3:
        return False
    try:
        return pycountry.currencies.lookup(v.upper()) is not None
    except LookupError:
        return False


def is_iso_country(v: str | None) -> bool:
    if not v or len(v) != 2:
        return False
    try:
        return pycountry.countries.lookup(v.upper()) is not None
    except LookupError:
        return False


def is_iso_language(v: str | None) -> bool:
    if not v or len(v) != 2:
        return False
    try:
        return pycountry.languages.lookup(v.lower()) is not None
    except LookupError:
        return False


def is_valid_url(v: str | None) -> bool:
    if not v:
        return False
    parsed = urlparse(v)
    return bool(parsed.scheme in {"http", "https"} and parsed.netloc)


def is_valid_email(v: str | None) -> bool:
    return bool(v and _EMAIL_RE.match(v))
```

```python
# packages/normalization/src/jobfitengine_normalization/validators/range_check.py
"""Range validation helpers."""

from __future__ import annotations

from decimal import Decimal


def salary_in_range(
    value: float | Decimal | int,
    upper: float | Decimal | int = 10_000_000,
    *,
    lower: float | Decimal | int = 0,
) -> bool:
    try:
        v = Decimal(str(value))
    except Exception:  # noqa: BLE001
        return False
    return Decimal(str(lower)) <= v <= Decimal(str(upper))
```

- [ ] **Step 4: Run to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_validators.py -v
```

Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/validators/ \
        packages/normalization/tests/test_validators.py
git commit -m "Normalization (M16): format + range validators."
```

---

## Task 17: Per-portal field-mapping YAML

Wire the 7 portals into `config/portals.example.yml` with their `normalization:` blocks. No code; data only. Tested end-to-end by Task 19.

**Files:**
- Modify: `config/portals.example.yml` (add `normalization:` to each portal entry)

- [ ] **Step 1: Inspect the existing file shape**

```bash
grep -n "^  - id:" /home/wjoane/Workspace/prototype/jobfitengine/config/portals.example.yml
```

- [ ] **Step 2: Append a `normalization:` block to each portal**

For each portal entry, add a `normalization:` block at the same nesting level as `scraping:`. The exact bodies below.

`lever-palantir`:
```yaml
    normalization:
      fields:
        title:           [{strategy: jsonpath, path: raw.title}]
        company_name:    [{strategy: jsonpath, path: raw.company}]
        description_html:[{strategy: jsonpath, path: raw.description_html}]
        description_plain:[{strategy: jsonpath, path: raw.description_plain}]
        apply_url:       [{strategy: jsonpath, path: raw.apply_url}]
        posted_at:       [{strategy: jsonpath, path: raw.posted_at}]
        primary_location:[{strategy: jsonpath, path: raw.location}]
        employment_type: [{strategy: enum_mapping, path: raw.commitment}]
        job_team:        [{strategy: jsonpath, path: raw.team}]
      enum_mappings:
        employment_type:
          Full-time: full_time
          Part-time: part_time
          Contract:  contract
          Intern:    internship
          Internship: internship
```

`ashby-demo`:
```yaml
    normalization:
      fields:
        title:           [{strategy: jsonpath, path: raw.title}]
        company_name:    [{strategy: jsonpath, path: raw.company}]
        description_html:[{strategy: jsonpath, path: raw.description_html}]
        description_plain:[{strategy: jsonpath, path: raw.description_plain}]
        apply_url:       [{strategy: jsonpath, path: raw.apply_url}]
        posted_at:       [{strategy: jsonpath, path: raw.posted_at}]
        primary_location:[{strategy: jsonpath, path: raw.location}]
        employment_type: [{strategy: enum_mapping, path: raw.employment_type}]
        job_team:        [{strategy: jsonpath, path: raw.team}]
        job_department:  [{strategy: jsonpath, path: raw.department}]
        salary_ashby:    [{strategy: jsonpath, path: raw.compensation}]
      enum_mappings:
        employment_type:
          FullTime:    full_time
          PartTime:    part_time
          Contract:    contract
          Intern:      internship
          Temporary:   temporary
```

`realworkfromanywhere`:
```yaml
    normalization:
      fields:
        title:           [{strategy: jsonpath, path: raw.title}]
        company_name:    [{strategy: jsonpath, path: raw.company}]
        company_logo:    [{strategy: jsonpath, path: raw.company_logo}]
        description_html:[{strategy: jsonpath, path: raw.description_html}]
        employment_type: [{strategy: enum_mapping, path: raw.employment_type}]
        remote_policy:   [{strategy: enum_mapping, path: raw.job_location_type}]
        posted_at:       [{strategy: jsonpath, path: raw.posted_at}]
        valid_through:   [{strategy: jsonpath, path: raw.valid_through}]
      enum_mappings:
        employment_type:
          FULL_TIME: full_time
          PART_TIME: part_time
          CONTRACTOR: contract
          INTERN: internship
        remote_policy:
          TELECOMMUTE: remote
          REMOTE: remote
          HYBRID: hybrid
          ONSITE: onsite
```

`workew`:
```yaml
    normalization:
      fields:
        title:           [{strategy: jsonpath, path: raw.title}]
        company_name:    [{strategy: jsonpath, path: raw.company}]
        company_logo:    [{strategy: jsonpath, path: raw.company_logo}]
        description_html:[{strategy: jsonpath, path: raw.description_html}]
        primary_location:[{strategy: jsonpath, path: raw.location}]
        posted_at:       [{strategy: jsonpath, path: raw.posted_at}]
        valid_through:   [{strategy: jsonpath, path: raw.valid_through}]
        # workew's "industry" field actually carries the employment_type
        employment_type: [{strategy: enum_mapping, path: raw.industry}]
      enum_mappings:
        employment_type:
          Full Time: full_time
          Part Time: part_time
          Contract:  contract
          Intern:    internship
          Freelance: freelance
```

`remotive`:
```yaml
    normalization:
      fields:
        title:           [{strategy: jsonpath, path: raw.title}]
        company_name:    [{strategy: jsonpath, path: raw.company}]
        description_html:[{strategy: jsonpath, path: raw.description_html}]
        apply_url:       [{strategy: jsonpath, path: raw.link}]
        posted_at:       [{strategy: jsonpath, path: raw.posted_at}]
        primary_location:[{strategy: jsonpath, path: raw.location}]
        employment_type: [{strategy: enum_mapping, path: raw.employment_type}]
        category:        [{strategy: jsonpath, path: raw.category}]
      enum_mappings:
        employment_type:
          full_time: full_time
          part_time: part_time
          contract:  contract
          internship: internship
          freelance:  freelance
```

`weworkremotely`:
```yaml
    normalization:
      fields:
        title:           [{strategy: jsonpath, path: raw.title}]
        description_html:[{strategy: jsonpath, path: raw.description_html}]
        apply_url:       [{strategy: jsonpath, path: raw.link}]
        posted_at:       [{strategy: jsonpath, path: raw.posted_at}]
        valid_through:   [{strategy: jsonpath, path: raw.expires_at}]
        primary_location:[{strategy: jsonpath, path: raw.region}]
        employment_type: [{strategy: enum_mapping, path: raw.employment_type}]
        category:        [{strategy: jsonpath, path: raw.category}]
        skills_raw:      [{strategy: jsonpath, path: raw.skills}]
      enum_mappings:
        employment_type:
          Full-Time: full_time
          Part-Time: part_time
          Contract:  contract
          Internship: internship
          Freelance: freelance
```

`actiris-brussels`:
```yaml
    normalization:
      fields:
        title:           [{strategy: jsonpath, path: raw.title}]
        description_html:[{strategy: jsonpath, path: raw.body_html}]
        description_plain:[{strategy: jsonpath, path: raw.body_text}]
        # Pulled from inside the body via regex/css
        primary_location:[{strategy: regex,
                           path: raw.body_text,
                           pattern: "Lieu\\s*:\\s*([^\\n]+)"}]
        contract_term:   [{strategy: regex,
                           path: raw.body_text,
                           pattern: "Type de contrat\\s*:\\s*([^\\n]+)"}]
        employment_type: [{strategy: regex,
                           path: raw.body_text,
                           pattern: "Temps de travail\\s*:\\s*([^\\n]+)"}]
        salary_min_raw:  [{strategy: regex,
                           path: raw.body_text,
                           pattern: "€\\s*([\\d.,]+)\\s*/\\s*u"}]
        posted_at:       [{strategy: regex,
                           path: raw.info_block,
                           pattern: "Créé le (\\d{1,2} \\w+ \\d{4})"}]
        languages_html:  [{strategy: jsonpath, path: raw.body_html}]
      enum_mappings:
        employment_type:
          Temps plein: full_time
          Temps partiel: part_time
        contract_term:
          Durée indéterminée: permanent
          Durée déterminée:   fixed_term
          Apprentissage:      apprenticeship
          Saisonnier:         seasonal
```

- [ ] **Step 3: Validate the YAML parses**

```bash
python -c "
import yaml
from pathlib import Path
from jobfitengine_normalization.config import load_normalization_configs
mappings = load_normalization_configs('config/portals.example.yml')
print('portals with normalization config:', sorted(mappings.keys()))
assert len(mappings) == 7, f'expected 7, got {len(mappings)}'
"
```

Expected: 7 portal IDs printed; no exception.

- [ ] **Step 4: Commit**

```bash
git add config/portals.example.yml
git commit -m "Normalization (M17): per-portal field-mapping configs for the 7 demo portals."
```

---

## Task 18: `NormalizationPipeline` orchestrator (`pipeline.py`)

The pipeline:
1. Iterates the configured `fields` in dependency order (e.g., `company_name` before `company`).
2. For each field, tries strategies in order until one returns `found=True`.
3. For each successful extraction, calls the relevant transformer + normalizer.
4. Records per-field provenance in `extraction_metadata`.
5. For unrecoverable per-field failures, appends to `extraction_errors`, sets `partial=True`, continues.
6. Assembles a `NormalizedJobVersion` (with children), computes `fingerprint_hash`, returns it.

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/pipeline.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/__init__.py` (export `NormalizationPipeline`)
- Create: `packages/normalization/tests/test_pipeline_smoke.py`

- [ ] **Step 1: Write the failing smoke test**

```python
# packages/normalization/tests/test_pipeline_smoke.py
"""End-to-end: tiny inline envelope → NormalizedJobVersion."""

from __future__ import annotations

from datetime import timezone

from jobfitengine_normalization import (
    FieldMappingConfig,
    NormalizationPipeline,
)
from jobfitengine_normalization.config import FieldStrategy
from jobfitengine_normalization.enums import EmploymentType


def test_lever_minimal() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title":         [FieldStrategy(strategy="jsonpath", path="raw.title")],
            "company_name":  [FieldStrategy(strategy="jsonpath", path="raw.company")],
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.description_html")],
            "apply_url":     [FieldStrategy(strategy="jsonpath", path="raw.apply_url")],
            "posted_at":     [FieldStrategy(strategy="jsonpath", path="raw.posted_at")],
            "primary_location": [FieldStrategy(strategy="jsonpath", path="raw.location")],
            "employment_type":  [FieldStrategy(strategy="enum_mapping", path="raw.commitment")],
        },
        enum_mappings={"employment_type": {"Full-time": "full_time"}},
    )
    envelope = {
        "schema_version": 1,
        "portal_id": "lever-palantir",
        "external_id": "abc",
        "canonical_url": "https://jobs.lever.co/palantir/abc",
        "content_hash": "sha256:deadbeef",
        "fetched_at": "2026-05-16T13:08:12Z",
        "raw": {
            "title": "Senior Engineer",
            "company": "Palantir",
            "description_html": "<p>Hello.</p>",
            "apply_url": "https://jobs.lever.co/palantir/abc/apply",
            "posted_at": 1776177179312,
            "location": "Seattle, WA",
            "commitment": "Full-time",
        },
    }

    pipeline = NormalizationPipeline(normalizer_version="0.1.0")
    nv = pipeline.run(envelope=envelope, config=cfg)

    assert nv.title == "Senior Engineer"
    assert nv.company.name == "Palantir"
    assert nv.employment_type == EmploymentType.FULL_TIME
    assert nv.locations and nv.locations[0].country_iso2 == "US"
    assert nv.locations[0].city == "Seattle"
    assert nv.posted_at and nv.posted_at.tzinfo is timezone.utc
    assert "title" in nv.extraction_metadata
    assert nv.extraction_metadata["title"]["strategy"] == "jsonpath"
    assert nv.fingerprint_hash.startswith("sha256:")


def test_missing_optional_field_records_error_and_continues() -> None:
    cfg = FieldMappingConfig(
        fields={
            "title":            [FieldStrategy(strategy="jsonpath", path="raw.title")],
            "company_name":     [FieldStrategy(strategy="jsonpath", path="raw.company")],
            "description_html": [FieldStrategy(strategy="jsonpath", path="raw.body_html")],
            # salary regex won't match
            "salary_min_raw":   [FieldStrategy(strategy="regex",
                                               path="raw.body_text",
                                               pattern=r"\$\d+\.\d+/h")],
        },
    )
    envelope = {
        "portal_id": "p", "external_id": "x",
        "canonical_url": "https://x", "content_hash": "h",
        "raw": {
            "title": "T", "company": "C",
            "body_html": "<p>desc</p>", "body_text": "no salary mentioned",
        },
    }
    pipeline = NormalizationPipeline(normalizer_version="0.1.0")
    nv = pipeline.run(envelope=envelope, config=cfg)
    assert nv.partial is True
    assert any(e.field == "salary_min_raw" for e in nv.extraction_errors)
    assert nv.title == "T"  # other fields still landed
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_pipeline_smoke.py -v
```

Expected: FAIL (ImportError).

- [ ] **Step 3: Write the pipeline**

```python
# packages/normalization/src/jobfitengine_normalization/pipeline.py
"""NormalizationPipeline: orchestrates extractors + transformers + normalizers.

The pipeline is SQLAlchemy-free. The caller (NormalizationService in
``apps/api``) is responsible for upserting the resulting
``NormalizedJobVersion`` into Postgres.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from .config import FieldMappingConfig, FieldStrategy
from .contracts import (
    ExtractionError,
    NormalizedCompany,
    NormalizedJobVersion,
    NormalizedLanguage,
    NormalizedLocation,
)
from .enums import (
    EmploymentType,
    NormalizationStatus,
    SalaryPeriod,
    ValidationStatus,
)
from .extractors import ExtractionResult, ExtractorContext, ExtractorStrategy
from .extractors.css_selector import CssSelectorExtractor
from .extractors.enum_mapping import EnumMappingExtractor
from .extractors.heuristic import HeuristicExtractor
from .extractors.html_to_markdown import HtmlToMarkdownExtractor
from .extractors.jsonpath import JsonPathExtractor
from .extractors.literal import LiteralExtractor
from .extractors.llm import LLMExtractor
from .extractors.regex import RegexExtractor
from .fingerprint import compute_fingerprint
from .normalizers.date import normalize_date
from .normalizers.language import parse_actiris_languages_html
from .normalizers.location import normalize_locations
from .normalizers.salary import (
    NormalizedSalary,
    normalize_salary_from_ashby_compensation,
    normalize_salary_from_regex,
)
from .transformers.string_cleanup import clean_string
from .transformers.url_normalize import normalize_url


class NormalizationPipeline:
    """Stateless orchestrator. Construct once, run many."""

    def __init__(self, *, normalizer_version: str) -> None:
        self._version = normalizer_version
        self._strategies: dict[str, ExtractorStrategy] = {
            "jsonpath": JsonPathExtractor(),
            "regex": RegexExtractor(),
            "html_to_markdown": HtmlToMarkdownExtractor(),
            "css_selector": CssSelectorExtractor(),
            "literal": LiteralExtractor(),
            "heuristic": HeuristicExtractor(),
            "llm": LLMExtractor(),
        }

    def run(
        self, *, envelope: dict[str, Any], config: FieldMappingConfig,
    ) -> NormalizedJobVersion:
        raw = envelope.get("raw") or {}
        ctx = ExtractorContext(raw=raw, envelope=envelope)
        meta: dict[str, Any] = {}
        errors: list[ExtractionError] = []
        extracted: dict[str, Any] = {}

        # Pre-bind enum_mapping extractors per field with their mappings.
        enum_mapping_per_field: dict[str, EnumMappingExtractor] = {
            field: EnumMappingExtractor(mappings=mapping)
            for field, mapping in config.enum_mappings.items()
        }

        for field, strategies in config.fields.items():
            result = self._try_strategies(field, strategies, ctx, enum_mapping_per_field)
            meta[field] = {
                "strategy": result.strategy,
                "raw_value": _shorten(result.raw_value),
                "source_path": result.source_path,
                "validation_status":
                    ValidationStatus.VALID.value if result.found
                    else ValidationStatus.MISSING.value,
                "processed_at": datetime.now(tz=timezone.utc).isoformat(),
            }
            if result.found:
                extracted[field] = result.raw_value
            else:
                errors.append(ExtractionError(
                    field=field,
                    strategies_attempted=[s.strategy for s in strategies],
                    reason=result.error or "no strategy matched",
                ))

        meta["_meta"] = {"normalizer_version": self._version}

        assembled = self._assemble(envelope=envelope, extracted=extracted)
        partial = bool(errors)

        return NormalizedJobVersion(
            portal_id=envelope["portal_id"],
            external_id=envelope["external_id"],
            canonical_url=envelope["canonical_url"],
            content_hash=envelope.get("content_hash") or "sha256:unknown",
            normalizer_version=self._version,
            normalization_status=(
                NormalizationStatus.COMPLETED if assembled["title"] else NormalizationStatus.FAILED
            ),
            normalized_at=datetime.now(tz=timezone.utc),
            title=assembled["title"] or "(missing title)",
            description_markdown=assembled["description_markdown"],
            description_plain=assembled["description_plain"],
            apply_url=assembled["apply_url"],
            posted_at=assembled["posted_at"],
            valid_through=assembled["valid_through"],
            source_url=envelope.get("canonical_url", ""),
            employment_type=assembled["employment_type"],
            contract_term=assembled["contract_term"],
            remote_policy=assembled["remote_policy"],
            category=assembled["category"],
            job_team=assembled["job_team"],
            job_department=assembled["job_department"],
            salary_min=assembled["salary_min"],
            salary_max=assembled["salary_max"],
            salary_currency=assembled["salary_currency"],
            salary_period=assembled["salary_period"],
            salary_equity=assembled["salary_equity"],
            salary_commission=assembled["salary_commission"],
            salary_tiers_raw=assembled["salary_tiers_raw"],
            skills_raw=assembled["skills_raw"],
            company=NormalizedCompany(
                name=assembled["company_name"] or "Unknown",
                logo_url=assembled["company_logo"],
            ),
            locations=assembled["locations"],
            languages=assembled["languages"],
            extraction_metadata=meta,
            extraction_errors=errors,
            partial=partial,
            fingerprint_hash=compute_fingerprint(
                title=assembled["title"],
                company_name=assembled["company_name"],
                primary_country=(assembled["locations"][0].country_iso2
                                  if assembled["locations"] else None),
                primary_city=(assembled["locations"][0].city
                               if assembled["locations"] else None),
                salary_min=assembled["salary_min"],
                salary_max=assembled["salary_max"],
                salary_currency=assembled["salary_currency"],
            ),
        )

    # --- internals --------------------------------------------------------

    def _try_strategies(
        self,
        field: str,
        strategies: list[FieldStrategy],
        ctx: ExtractorContext,
        enum_mapping_per_field: dict[str, EnumMappingExtractor],
    ) -> ExtractionResult:
        last: ExtractionResult = ExtractionResult(found=False, strategy="(none)")
        for spec in strategies:
            extractor = (
                enum_mapping_per_field[field]
                if spec.strategy == "enum_mapping" and field in enum_mapping_per_field
                else self._strategies.get(spec.strategy)
            )
            if extractor is None:
                last = ExtractionResult(found=False, strategy=spec.strategy,
                                        error=f"unknown strategy {spec.strategy!r}")
                continue
            res = extractor.extract(spec, ctx)
            if res.found:
                return res
            last = res
        return last

    def _assemble(
        self, *, envelope: dict[str, Any], extracted: dict[str, Any],
    ) -> dict[str, Any]:
        """Apply transformers + normalizers, return the dict consumed by the contract."""
        raw_company_name = extracted.get("company_name") or extracted.get("company")
        raw_locations = extracted.get("primary_location")
        country_hint = "BE" if envelope.get("portal_id") == "actiris-brussels" else None

        description_html = extracted.get("description_html")
        description_md = ""
        if description_html:
            md_res = HtmlToMarkdownExtractor().extract(
                FieldStrategy(strategy="html_to_markdown", path="raw.__inline__"),
                ExtractorContext(raw={"__inline__": description_html}, envelope={"raw": {"__inline__": description_html}}),
            )
            if md_res.found:
                description_md = md_res.raw_value

        salary_data: NormalizedSalary = NormalizedSalary()
        if "salary_ashby" in extracted and isinstance(extracted["salary_ashby"], dict):
            salary_data = normalize_salary_from_ashby_compensation(extracted["salary_ashby"])
        elif extracted.get("salary_min_raw"):
            salary_data = normalize_salary_from_regex(
                raw_min=extracted.get("salary_min_raw"),
                raw_max=extracted.get("salary_max_raw"),
                currency_symbol="€" if envelope.get("portal_id") == "actiris-brussels" else None,
                period_hint="hourly" if envelope.get("portal_id") == "actiris-brussels" else None,
            )

        languages = []
        if extracted.get("languages_html"):
            languages = parse_actiris_languages_html(extracted["languages_html"])

        emp_type = extracted.get("employment_type")
        emp_enum = EmploymentType(emp_type) if emp_type in {e.value for e in EmploymentType} else None

        return {
            "title": clean_string(extracted.get("title")),
            "company_name": clean_string(raw_company_name),
            "company_logo": normalize_url(extracted.get("company_logo")),
            "description_markdown": description_md or "",
            "description_plain": clean_string(extracted.get("description_plain")),
            "apply_url": normalize_url(extracted.get("apply_url")),
            "posted_at": normalize_date(
                extracted.get("posted_at"),
                locale_hint="fr" if envelope.get("portal_id") == "actiris-brussels" else None,
            ),
            "valid_through": normalize_date(extracted.get("valid_through")),
            "employment_type": emp_enum,
            "contract_term": None,  # tagged for next iteration; only Actiris produces signal today
            "remote_policy": _maybe_remote_policy(extracted.get("remote_policy")),
            "category": clean_string(extracted.get("category")),
            "job_team": clean_string(extracted.get("job_team")),
            "job_department": clean_string(extracted.get("job_department")),
            "salary_min": salary_data.salary_min,
            "salary_max": salary_data.salary_max,
            "salary_currency": salary_data.salary_currency,
            "salary_period": salary_data.salary_period,
            "salary_equity": salary_data.salary_equity,
            "salary_commission": salary_data.salary_commission,
            "salary_tiers_raw": salary_data.salary_tiers_raw,
            "skills_raw": clean_string(extracted.get("skills_raw")),
            "locations": normalize_locations(raw_locations, country_hint=country_hint),
            "languages": languages,
        }


def _maybe_remote_policy(v: str | None):
    if v in {"remote", "hybrid", "onsite"}:
        from .enums import RemotePolicy
        return RemotePolicy(v)
    return None


def _shorten(v: Any, limit: int = 200) -> Any:
    if isinstance(v, str) and len(v) > limit:
        return v[:limit] + "…"
    return v
```

```python
# packages/normalization/src/jobfitengine_normalization/__init__.py
from .config import FieldMappingConfig, FieldStrategy, load_normalization_configs
from .contracts import (
    NormalizedCompany,
    NormalizedJobVersion,
    NormalizedLanguage,
    NormalizedLocation,
)
from .pipeline import NormalizationPipeline

__all__ = [
    "FieldMappingConfig", "FieldStrategy", "load_normalization_configs",
    "NormalizedCompany", "NormalizedJobVersion",
    "NormalizedLanguage", "NormalizedLocation",
    "NormalizationPipeline",
]
```

- [ ] **Step 4: Run to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_pipeline_smoke.py -v
```

Expected: PASS — 2 tests.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/pipeline.py \
        packages/normalization/src/jobfitengine_normalization/__init__.py \
        packages/normalization/tests/test_pipeline_smoke.py
git commit -m "Normalization (M18): NormalizationPipeline orchestrator."
```

---

## Task 19: Per-portal fixture pipeline tests (parametrized)

Run the pipeline against one tiny raw envelope per portal. Each fixture is a hand-crafted reduction of a real `data/raw/ingestion/...` file so the test stays small but exercises the portal's quirks.

**Prerequisite:** `data/raw/ingestion/<portal>/...` must be populated. If empty, run `make ingest-demo` first (or `python scripts/run_ingestion_demo.py`).

**Files:**
- Create: `packages/normalization/tests/fixtures/__init__.py` (empty)
- Create: `packages/normalization/tests/fixtures/raw_lever.json`
- Create: `packages/normalization/tests/fixtures/raw_ashby.json`
- Create: `packages/normalization/tests/fixtures/raw_realworkfromanywhere.json`
- Create: `packages/normalization/tests/fixtures/raw_workew.json`
- Create: `packages/normalization/tests/fixtures/raw_remotive.json`
- Create: `packages/normalization/tests/fixtures/raw_weworkremotely.json`
- Create: `packages/normalization/tests/fixtures/raw_actiris.json`
- Create: `packages/normalization/tests/test_pipeline_per_portal.py`

- [ ] **Step 1: Copy minimal fixtures from the real raw artifacts**

For each portal, create a fixture by copying the *real* file from `data/raw/ingestion/<portal>/...` and trimming the `description_html` / `body_html` / `body_text` fields to ~300 characters to keep the test fixture small. Keep all field keys intact. Use this command to inspect the originals:

```bash
for portal in lever-palantir ashby-demo realworkfromanywhere workew remotive weworkremotely actiris-brussels; do
  f=$(find data/raw/ingestion/$portal -type f -name "*.json" | head -1)
  echo "=== $portal: $f ==="
done
```

Then for each, create the trimmed fixture file (one example for `lever-palantir`):

```bash
python -c "
import json, pathlib
src = pathlib.Path('data/raw/ingestion/lever-palantir').rglob('*.json').__next__()
data = json.loads(src.read_text())
for k in ('description_html', 'description_plain'):
  if k in data['raw'] and len(data['raw'][k]) > 400:
    data['raw'][k] = data['raw'][k][:400] + '…'
dst = pathlib.Path('packages/normalization/tests/fixtures/raw_lever.json')
dst.parent.mkdir(parents=True, exist_ok=True)
dst.write_text(json.dumps(data, indent=2, ensure_ascii=False))
print(dst)
"
```

Repeat for each of the other six portals, substituting the portal slug and the destination filename (`raw_ashby.json`, etc.).

- [ ] **Step 2: Write the parametrized test**

```python
# packages/normalization/tests/test_pipeline_per_portal.py
"""Run the pipeline against one real-ish fixture per portal.

The fixtures were sampled from data/raw/ingestion/... with descriptions
trimmed to keep them small. Each test asserts only the fields the portal
actually produces, accepting the others as NULL.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jobfitengine_normalization import NormalizationPipeline, load_normalization_configs

FIXTURE_DIR = Path(__file__).parent / "fixtures"
CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "portals.example.yml"


@pytest.fixture(scope="module")
def configs():
    return load_normalization_configs(CONFIG_PATH)


def _load(name: str) -> dict:
    return json.loads((FIXTURE_DIR / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "fixture, portal_id, expectations",
    [
        ("raw_lever.json", "lever-palantir", {
            "title_truthy": True, "company_truthy": True,
            "location_country": "US",
        }),
        ("raw_ashby.json", "ashby-demo", {
            "title_truthy": True, "company_truthy": True,
            "salary_min_truthy": True, "salary_currency": "USD",
        }),
        ("raw_realworkfromanywhere.json", "realworkfromanywhere", {
            "title_truthy": True, "company_truthy": True,
            "remote_policy": "remote",
        }),
        ("raw_workew.json", "workew", {
            "title_truthy": True, "company_truthy": True,
        }),
        ("raw_remotive.json", "remotive", {
            "title_truthy": True, "company_truthy": True,
            "employment_type": "full_time",
        }),
        ("raw_weworkremotely.json", "weworkremotely", {
            "title_truthy": True,
            "employment_type": "full_time",
            "skills_truthy": True,
        }),
        ("raw_actiris.json", "actiris-brussels", {
            "title_truthy": True,
            "languages_truthy": True,
            "salary_currency": "EUR",
        }),
    ],
)
def test_pipeline_per_portal(configs, fixture, portal_id, expectations) -> None:
    cfg = configs[portal_id]
    envelope = _load(fixture)
    pipeline = NormalizationPipeline(normalizer_version="0.1.0")
    nv = pipeline.run(envelope=envelope, config=cfg)

    assert nv.portal_id == portal_id
    assert nv.fingerprint_hash.startswith("sha256:")
    assert nv.normalization_status.value in {"completed", "failed"}

    if expectations.get("title_truthy"):
        assert nv.title and nv.title != "(missing title)"
    if expectations.get("company_truthy"):
        assert nv.company.name and nv.company.name != "Unknown"
    if "location_country" in expectations:
        assert nv.locations
        assert nv.locations[0].country_iso2 == expectations["location_country"]
    if "remote_policy" in expectations:
        assert nv.remote_policy and nv.remote_policy.value == expectations["remote_policy"]
    if "employment_type" in expectations:
        assert nv.employment_type and nv.employment_type.value == expectations["employment_type"]
    if expectations.get("salary_min_truthy"):
        assert nv.salary_min is not None and nv.salary_min > 0
    if "salary_currency" in expectations:
        assert nv.salary_currency == expectations["salary_currency"]
    if expectations.get("skills_truthy"):
        assert nv.skills_raw  # raw skills text present
    if expectations.get("languages_truthy"):
        assert nv.languages
```

- [ ] **Step 3: Run the tests**

```bash
cd packages/normalization && python -m pytest tests/test_pipeline_per_portal.py -v
```

Expected: PASS — 7 tests. Iterate on field-mapping configs (Task 17) and pipeline assembly (Task 18) if any portal's expectations don't match.

- [ ] **Step 4: Commit**

```bash
git add packages/normalization/tests/fixtures/ \
        packages/normalization/tests/test_pipeline_per_portal.py
git commit -m "Normalization (M19): per-portal fixture pipeline tests (7 portals)."
```

---

## Task 20: `NormalizationService` (SQLAlchemy persistence)

The service is the bridge between the package's `NormalizedJobVersion` Pydantic output and the canonical SQLAlchemy models. It owns upsert logic, `is_current` flipping, and the `(job_id, content_hash)` idempotency guarantee.

**Files:**
- Create: `apps/api/app/services/normalization/__init__.py`
- Create: `apps/api/app/services/normalization/service.py`
- Create: `apps/api/tests/test_normalization_service.py`

- [ ] **Step 1: Write the failing test**

```python
# apps/api/tests/test_normalization_service.py
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.models import canonical, ingestion as ing
from app.services.normalization.service import NormalizationService
from jobfitengine_normalization.contracts import (
    NormalizedCompany,
    NormalizedJobVersion,
    NormalizedLocation,
)
from jobfitengine_normalization.enums import NormalizationStatus


@pytest.fixture()
def session():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    with Local() as s:
        portal = ing.IngestionPortal(portal_id="lever-palantir", name="Lever Palantir")
        s.add(portal)
        s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id="abc",
            canonical_url="https://jobs.lever.co/palantir/abc",
            listing_url="https://jobs.lever.co/palantir/abc",
        )
        s.add(listing)
        snapshot = ing.RawListingSnapshot(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            driver="json_api",
            storage_key="x/y/z.json",
            content_hash="sha256:abc",
            fetched_at=datetime.now(tz=timezone.utc),
        )
        s.add(snapshot)
        norm_job = ing.NormalizerJob(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snapshot.id,
        )
        s.add(norm_job)
        s.commit()
        yield s, portal, listing, snapshot, norm_job


def _make_nv(content_hash: str = "sha256:abc") -> NormalizedJobVersion:
    return NormalizedJobVersion(
        portal_id="lever-palantir",
        external_id="abc",
        canonical_url="https://jobs.lever.co/palantir/abc",
        content_hash=content_hash,
        normalizer_version="0.1.0",
        normalization_status=NormalizationStatus.COMPLETED,
        normalized_at=datetime.now(tz=timezone.utc),
        title="Senior Engineer",
        description_markdown="hello",
        source_url="https://jobs.lever.co/palantir/abc",
        company=NormalizedCompany(name="Palantir"),
        fingerprint_hash="sha256:fp",
        extraction_metadata={"title": {"strategy": "jsonpath"}},
        locations=[NormalizedLocation(raw_text="Seattle, WA", country_iso2="US",
                                       region="WA", city="Seattle", is_primary=True)],
    )


def test_first_persist_creates_company_job_and_version(session) -> None:
    s, portal, listing, snapshot, norm_job = session
    svc = NormalizationService(s)
    svc.persist(nv=_make_nv(), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id)

    companies = s.scalars(select(canonical.Company)).all()
    jobs = s.scalars(select(canonical.Job)).all()
    versions = s.scalars(select(canonical.JobVersion)).all()
    assert len(companies) == 1 and companies[0].display_name == "Palantir"
    assert len(jobs) == 1 and jobs[0].external_id == "abc"
    assert len(versions) == 1
    assert versions[0].is_current is True
    assert versions[0].locations[0].country_iso2 == "US"


def test_same_content_hash_is_noop(session) -> None:
    s, portal, listing, snapshot, norm_job = session
    svc = NormalizationService(s)
    svc.persist(nv=_make_nv(), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id)
    svc.persist(nv=_make_nv(), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id)

    versions = s.scalars(select(canonical.JobVersion)).all()
    assert len(versions) == 1, "second persist with same content_hash must be a no-op"


def test_new_content_hash_flips_is_current(session) -> None:
    s, portal, listing, snapshot, norm_job = session
    svc = NormalizationService(s)
    svc.persist(nv=_make_nv("sha256:v1"), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id)
    svc.persist(nv=_make_nv("sha256:v2"), normalizer_job_uid=norm_job.id, raw_snapshot_uid=snapshot.id)

    versions = s.scalars(select(canonical.JobVersion)).all()
    assert len(versions) == 2
    current = [v for v in versions if v.is_current]
    assert len(current) == 1 and current[0].content_hash == "sha256:v2"
```

- [ ] **Step 2: Run to verify it fails**

```bash
cd apps/api && pytest tests/test_normalization_service.py -v
```

Expected: FAIL (module not found).

- [ ] **Step 3: Write the service**

```python
# apps/api/app/services/normalization/__init__.py
from .service import NormalizationService

__all__ = ["NormalizationService"]
```

```python
# apps/api/app/services/normalization/service.py
"""Persistence layer for normalized job versions.

Converts a :class:`NormalizedJobVersion` Pydantic document into the
canonical Postgres rows (``companies``, ``jobs``, ``job_versions``,
``job_locations``, ``job_languages``) using portable upsert idioms
(merge + check). The ``(job_id, content_hash)`` UNIQUE on
``job_versions`` is the idempotency boundary.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import canonical, ingestion as ing
from jobfitengine_normalization.contracts import (
    NormalizedJobVersion,
    NormalizedLocation,
    NormalizedLanguage,
)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class NormalizationService:
    """Stateless service. Each call owns its own short transaction."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def persist(
        self, *,
        nv: NormalizedJobVersion,
        normalizer_job_uid: uuid.UUID,
        raw_snapshot_uid: uuid.UUID,
    ) -> canonical.JobVersion | None:
        """Upsert one normalized job version. Returns the new row or None if no-op."""

        company = self._upsert_company(nv)
        portal = self._s.execute(
            select(ing.IngestionPortal).where(ing.IngestionPortal.portal_id == nv.portal_id)
        ).scalar_one()
        listing = self._s.execute(
            select(ing.SourceListingRef).where(
                ing.SourceListingRef.portal_uid == portal.id,
                ing.SourceListingRef.external_id == nv.external_id,
            )
        ).scalar_one()
        job = self._upsert_job(nv, company_id=company.id, portal_uid=portal.id,
                                source_listing_ref_uid=listing.id)

        existing = self._s.execute(
            select(canonical.JobVersion).where(
                canonical.JobVersion.job_id == job.id,
                canonical.JobVersion.content_hash == nv.content_hash,
            )
        ).scalar_one_or_none()
        if existing is not None:
            return None  # idempotent no-op

        # Flip the previous current row, then insert the new one as current.
        self._s.execute(
            update(canonical.JobVersion)
            .where(canonical.JobVersion.job_id == job.id,
                   canonical.JobVersion.is_current.is_(True))
            .values(is_current=False)
        )

        version = canonical.JobVersion(
            job_id=job.id,
            raw_snapshot_uid=raw_snapshot_uid,
            normalizer_job_uid=normalizer_job_uid,
            content_hash=nv.content_hash,
            is_current=True,
            normalization_status=nv.normalization_status,
            normalized_at=nv.normalized_at,
            normalizer_version=nv.normalizer_version,
            title=nv.title,
            description_markdown=nv.description_markdown,
            description_plain=nv.description_plain,
            apply_url=nv.apply_url,
            posted_at=nv.posted_at,
            valid_through=nv.valid_through,
            source_url=nv.source_url,
            language_of_listing=nv.language_of_listing,
            employment_type=nv.employment_type,
            contract_term=nv.contract_term,
            seniority=nv.seniority,
            category=nv.category,
            job_team=nv.job_team,
            job_department=nv.job_department,
            remote_policy=nv.remote_policy,
            work_from_anywhere=nv.work_from_anywhere,
            wfa_days_per_year=nv.wfa_days_per_year,
            timezone_overlap_hours=nv.timezone_overlap_hours,
            relocation_offered=nv.relocation_offered,
            visa_sponsorship=nv.visa_sponsorship,
            salary_min=nv.salary_min,
            salary_max=nv.salary_max,
            salary_currency=nv.salary_currency,
            salary_period=nv.salary_period,
            salary_equity=nv.salary_equity,
            salary_commission=nv.salary_commission,
            salary_tiers_raw=nv.salary_tiers_raw,
            experience_min_years=nv.experience_min_years,
            experience_max_years=nv.experience_max_years,
            education_min=nv.education_min,
            skills_raw=nv.skills_raw,
            skills=nv.skills,
            extraction_metadata=nv.extraction_metadata,
            extraction_errors=[e.model_dump() for e in nv.extraction_errors],
            partial=nv.partial,
            fingerprint_hash=nv.fingerprint_hash,
        )
        self._s.add(version)
        self._s.flush()

        for loc in nv.locations:
            self._s.add(self._location_row(version.id, loc))
        for lang in nv.languages:
            self._s.add(self._language_row(version.id, lang))

        self._s.commit()
        return version

    # --- upserts ---------------------------------------------------------

    def _upsert_company(self, nv: NormalizedJobVersion) -> canonical.Company:
        name_canonical = nv.company.name.strip().lower()
        existing = self._s.execute(
            select(canonical.Company).where(canonical.Company.name_canonical == name_canonical)
        ).scalar_one_or_none()
        if existing is not None:
            existing.display_name = nv.company.name
            if nv.company.logo_url:
                existing.logo_url = nv.company.logo_url
            existing.updated_at = _utcnow()
            return existing
        row = canonical.Company(
            name_canonical=name_canonical,
            display_name=nv.company.name,
            website_url=nv.company.website_url,
            logo_url=nv.company.logo_url,
            hq_country_iso2=nv.company.hq_country_iso2,
            company_size_bucket=nv.company.company_size_bucket,
            company_type=nv.company.company_type,
        )
        self._s.add(row)
        self._s.flush()
        return row

    def _upsert_job(
        self, nv: NormalizedJobVersion, *,
        company_id: uuid.UUID, portal_uid: uuid.UUID, source_listing_ref_uid: uuid.UUID,
    ) -> canonical.Job:
        existing = self._s.execute(
            select(canonical.Job).where(
                canonical.Job.portal_uid == portal_uid,
                canonical.Job.external_id == nv.external_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.last_seen_at = _utcnow()
            existing.canonical_url = nv.canonical_url
            existing.updated_at = _utcnow()
            return existing
        row = canonical.Job(
            company_id=company_id,
            portal_uid=portal_uid,
            external_id=nv.external_id,
            canonical_url=nv.canonical_url,
            source_listing_ref_uid=source_listing_ref_uid,
            first_seen_at=_utcnow(),
            last_seen_at=_utcnow(),
        )
        self._s.add(row)
        self._s.flush()
        return row

    @staticmethod
    def _location_row(job_version_id: uuid.UUID, loc: NormalizedLocation) -> canonical.JobLocation:
        return canonical.JobLocation(
            job_version_id=job_version_id,
            country_iso2=loc.country_iso2,
            region=loc.region,
            city=loc.city,
            raw_text=loc.raw_text,
            is_primary=loc.is_primary,
        )

    @staticmethod
    def _language_row(job_version_id: uuid.UUID, lang: NormalizedLanguage) -> canonical.JobLanguage:
        return canonical.JobLanguage(
            job_version_id=job_version_id,
            language_iso639_1=lang.language_iso639_1,
            level=lang.level,
            requirement=lang.requirement,
            skills_breakdown=lang.skills_breakdown,
            raw_text=lang.raw_text,
        )
```

- [ ] **Step 4: Run to verify it passes**

```bash
cd apps/api && pytest tests/test_normalization_service.py -v
```

Expected: PASS — 3 tests.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/normalization/ \
        apps/api/tests/test_normalization_service.py
git commit -m "Normalization (M20): NormalizationService (Pydantic→SQLAlchemy upsert)."
```

---

## Task 21: Celery task wrapper (`normalize_listing`)

Wraps `NormalizationService` for the worker. Thin: load config, fetch raw envelope from artifact store, run pipeline, persist, mark `normalizer_jobs.status='completed'`.

**Files:**
- Create: `apps/api/app/workers/normalization_tasks.py`
- Modify: `apps/api/app/workers/celery_app.py` (register the new task module)
- Create: `apps/api/tests/test_normalization_tasks.py`

- [ ] **Step 1: Inspect the existing celery app**

```bash
sed -n '1,60p' /home/wjoane/Workspace/prototype/jobfitengine/apps/api/app/workers/celery_app.py
```

Note the `include=` list. The new module must be added there.

- [ ] **Step 2: Write the failing test**

```python
# apps/api/tests/test_normalization_tasks.py
"""normalize_listing wires together pipeline + service."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.models import canonical, ingestion as ing
from app.workers.normalization_tasks import normalize_listing_callable


@pytest.fixture()
def session(tmp_path):
    # File-backed SQLite so multiple sessions (the seed session and the
    # session the callable opens via session_factory) see the same data.
    # An in-memory DB would be connection-scoped and invisible to the
    # second session.
    eng = create_engine(f"sqlite:///{tmp_path}/db.sqlite")
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    yield Local
    eng.dispose()


def _seed(session_factory, *, raw_path: Path) -> tuple[uuid.UUID, uuid.UUID]:
    with session_factory() as s:
        portal = ing.IngestionPortal(portal_id="lever-palantir", name="Lever Palantir")
        s.add(portal)
        s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id, external_id="abc",
            canonical_url="https://x/abc", listing_url="https://x/abc",
        )
        s.add(listing)
        snap = ing.RawListingSnapshot(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            driver="json_api",
            storage_key=str(raw_path),
            content_hash="sha256:abc",
            fetched_at=datetime.now(tz=timezone.utc),
        )
        s.add(snap)
        norm_job = ing.NormalizerJob(
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snap.id,
        )
        s.add(norm_job)
        s.commit()
        return norm_job.id, snap.id


def _write_raw(tmp_path: Path) -> Path:
    raw = {
        "schema_version": 1,
        "portal_id": "lever-palantir",
        "external_id": "abc",
        "canonical_url": "https://jobs.lever.co/palantir/abc",
        "content_hash": "sha256:abc",
        "fetched_at": "2026-05-16T13:08:12Z",
        "raw": {
            "title": "Senior Engineer",
            "company": "Palantir",
            "description_html": "<p>Hi</p>",
            "apply_url": "https://x/apply",
            "location": "Seattle, WA",
            "commitment": "Full-time",
            "posted_at": 1776177179312,
        },
    }
    p = tmp_path / "envelope.json"
    p.write_text(json.dumps(raw))
    return p


def test_callable_persists_and_marks_job_completed(session, tmp_path) -> None:
    raw_path = _write_raw(tmp_path)
    norm_job_id, _ = _seed(session, raw_path=raw_path)

    normalize_listing_callable(
        normalizer_job_id=str(norm_job_id),
        session_factory=session,
        config_path="config/portals.example.yml",
        artifact_root=str(raw_path.parent),
        normalizer_version="0.1.0",
    )

    with session() as s:
        job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == norm_job_id)).one()
        assert job.status == "completed"
        versions = s.scalars(select(canonical.JobVersion)).all()
        assert len(versions) == 1 and versions[0].title == "Senior Engineer"
```

- [ ] **Step 3: Run to verify it fails**

```bash
cd apps/api && pytest tests/test_normalization_tasks.py -v
```

Expected: FAIL.

- [ ] **Step 4: Write the worker module**

```python
# apps/api/app/workers/normalization_tasks.py
"""Celery task for the normalization pipeline.

The task is a thin wrapper around ``normalize_listing_callable`` so the
business logic can be unit-tested without a broker.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import settings
from app.db.session import get_session_factory
from app.models import ingestion as ing
from app.services.normalization import NormalizationService
from app.workers.celery_app import celery_app
from jobfitengine_normalization import (
    NormalizationPipeline,
    load_normalization_configs,
)

log = logging.getLogger(__name__)
NORMALIZER_VERSION = "0.1.0"


def normalize_listing_callable(  # noqa: PLR0913
    *,
    normalizer_job_id: str,
    session_factory: Callable[[], Session] | None = None,
    config_path: str | Path | None = None,
    artifact_root: str | Path | None = None,
    normalizer_version: str = NORMALIZER_VERSION,
) -> None:
    """The actual work — separated for direct invocation in tests."""

    session_factory = session_factory or get_session_factory()
    config_path = Path(config_path or settings.portals_config_path)
    artifact_root = Path(artifact_root) if artifact_root else None

    configs = load_normalization_configs(config_path)
    job_uid = uuid.UUID(normalizer_job_id)

    with session_factory() as s:
        norm_job = s.scalars(select(ing.NormalizerJob).where(ing.NormalizerJob.id == job_uid)).one()
        snapshot = s.scalars(
            select(ing.RawListingSnapshot).where(ing.RawListingSnapshot.id == norm_job.raw_snapshot_uid)
        ).one()
        portal = s.scalars(
            select(ing.IngestionPortal).where(ing.IngestionPortal.id == norm_job.portal_uid)
        ).one()

        if portal.portal_id not in configs:
            norm_job.status = "failed"
            norm_job.last_error = f"no normalization config for portal {portal.portal_id!r}"
            norm_job.completed_at = datetime.now(tz=timezone.utc)
            s.commit()
            return

        envelope = _load_envelope(snapshot.storage_key, artifact_root)
        pipeline = NormalizationPipeline(normalizer_version=normalizer_version)
        nv = pipeline.run(envelope=envelope, config=configs[portal.portal_id])

        norm_job.status = "in_progress"
        norm_job.started_at = datetime.now(tz=timezone.utc)
        s.commit()

        svc = NormalizationService(s)
        try:
            svc.persist(
                nv=nv,
                normalizer_job_uid=norm_job.id,
                raw_snapshot_uid=snapshot.id,
            )
        except Exception as exc:  # noqa: BLE001
            log.exception("normalization persist failed", extra={"normalizer_job_id": str(job_uid)})
            norm_job.status = "failed"
            norm_job.last_error = str(exc)[:1000]
            norm_job.completed_at = datetime.now(tz=timezone.utc)
            s.commit()
            raise
        norm_job.status = "completed"
        norm_job.completed_at = datetime.now(tz=timezone.utc)
        norm_job.attempts += 1
        s.commit()


def _load_envelope(storage_key: str, artifact_root: Path | None) -> dict:
    """Load the raw envelope from disk or object storage.

    In production the storage_key resolves via the artifact store
    abstraction; for MVP we read directly from filesystem under
    ``artifact_root`` to keep the worker dependency-light.
    """
    if artifact_root is None:
        artifact_root = Path(settings.raw_artifact_root)
    path = artifact_root / storage_key if not Path(storage_key).is_absolute() else Path(storage_key)
    return json.loads(path.read_text(encoding="utf-8"))


@celery_app.task(
    name="app.workers.normalization_tasks.normalize_listing",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def normalize_listing(normalizer_job_id: str) -> None:
    normalize_listing_callable(normalizer_job_id=normalizer_job_id)
```

- [ ] **Step 5: Register the task in the Celery app**

Open `apps/api/app/workers/celery_app.py`. Locate the `include=[...]` argument to `Celery(...)` (or the equivalent `imports`/`task_modules` configuration). Append `"app.workers.normalization_tasks"` to that list.

If `settings.raw_artifact_root` doesn't yet exist, add it to `app/core/config.py`:

```python
raw_artifact_root: Path = Path("data/raw/ingestion")
```

- [ ] **Step 6: Run to verify it passes**

```bash
cd apps/api && pytest tests/test_normalization_tasks.py -v
```

Expected: PASS — 1 test.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/workers/normalization_tasks.py \
        apps/api/app/workers/celery_app.py \
        apps/api/app/core/config.py \
        apps/api/tests/test_normalization_tasks.py
git commit -m "Normalization (M21): Celery task wrapper around the pipeline + service."
```

---

## Task 22: Demo script `run_normalization_demo.py`

Mirrors `scripts/run_ingestion_demo.py`. No SQLAlchemy. Reads raw envelopes from `data/raw/ingestion/`, runs the pipeline, writes normalized output JSON to `data/processed/normalization/`.

**Files:**
- Create: `scripts/run_normalization_demo.py`

- [ ] **Step 1: Write the script**

```python
#!/usr/bin/env python3
"""Demo: normalize every raw artifact in data/raw/ingestion/.

Symmetric to scripts/run_ingestion_demo.py. Reads raw envelopes from
disk, runs the normalization pipeline, and writes:

  data/processed/normalization/<portal>/<yyyy>/<mm>/<dd>/<external_id>/<snapshot_id>.json
  data/processed/normalization/_summary.json

The script never touches Postgres.

Usage:
    python scripts/run_normalization_demo.py
    python scripts/run_normalization_demo.py --portal lever-palantir
    python scripts/run_normalization_demo.py --in ./data/raw/ingestion --out ./tmp --limit 5
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

_REPO_ROOT = Path(__file__).resolve().parent.parent
for sub in ("ingestion", "normalization"):
    src = _REPO_ROOT / "packages" / sub / "src"
    if src.exists() and str(src) not in sys.path:
        sys.path.insert(0, str(src))

from jobfitengine_normalization import (  # noqa: E402
    NormalizationPipeline,
    load_normalization_configs,
)

NORMALIZER_VERSION = "0.1.0"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config", default=str(_REPO_ROOT / "config" / "portals.example.yml"))
    p.add_argument("--in", dest="in_dir", default=str(_REPO_ROOT / "data" / "raw" / "ingestion"))
    p.add_argument("--out", dest="out_dir",
                   default=str(_REPO_ROOT / "data" / "processed" / "normalization"))
    p.add_argument("--portal", action="append")
    p.add_argument("--limit", type=int, default=None,
                   help="Cap the number of artifacts processed per portal (handy when iterating)")
    p.add_argument("--log-level", default="INFO")
    return p.parse_args()


def _iter_artifacts(in_dir: Path, portal: str) -> Iterable[Path]:
    return sorted((in_dir / portal).rglob("*.json"))


def main() -> int:
    args = parse_args()
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    log = logging.getLogger("normalization-demo")

    configs = load_normalization_configs(args.config)
    in_dir = Path(args.in_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    selected_portals = sorted(configs.keys())
    if args.portal:
        selected_portals = [p for p in selected_portals if p in set(args.portal)]
    if not selected_portals:
        log.error("No portals selected.")
        return 2

    pipeline = NormalizationPipeline(normalizer_version=NORMALIZER_VERSION)
    summary: dict[str, dict[str, int | dict]] = {}
    overall_ok = True

    for portal in selected_portals:
        artifacts = list(_iter_artifacts(in_dir, portal))
        if args.limit:
            artifacts = artifacts[: args.limit]
        if not artifacts:
            log.warning("portal=%s no artifacts found under %s", portal, in_dir / portal)
            continue

        counts = {"processed": 0, "completed": 0, "partial": 0, "failed": 0}
        strategy_hist: Counter[str] = Counter()
        validation_failure_hist: Counter[str] = Counter()

        for src in artifacts:
            try:
                envelope = json.loads(src.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                log.error("invalid JSON at %s: %s", src, exc)
                counts["failed"] += 1
                continue
            nv = pipeline.run(envelope=envelope, config=configs[portal])
            counts["processed"] += 1
            if nv.normalization_status.value == "completed":
                counts["completed"] += 1
            if nv.partial:
                counts["partial"] += 1
            if nv.normalization_status.value == "failed":
                counts["failed"] += 1
            for field, meta in nv.extraction_metadata.items():
                if field == "_meta":
                    continue
                strategy_hist[f"{field}::{meta.get('strategy', 'none')}"] += 1
                if meta.get("validation_status") in {"missing", "invalid"}:
                    validation_failure_hist[field] += 1

            rel = src.relative_to(in_dir / portal)
            dst = out_dir / portal / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(nv.model_dump_json(indent=2), encoding="utf-8")

        log.info("portal=%s processed=%d completed=%d partial=%d failed=%d",
                 portal, counts["processed"], counts["completed"],
                 counts["partial"], counts["failed"])
        if counts["completed"] == 0:
            overall_ok = False
        summary[portal] = {
            **counts,
            "strategy_histogram": dict(strategy_hist),
            "validation_failure_histogram": dict(validation_failure_hist),
        }

    summary_path = out_dir / "_summary.json"
    summary_path.write_text(json.dumps({
        "generated_at": datetime.now(tz=timezone.utc).isoformat(),
        "normalizer_version": NORMALIZER_VERSION,
        "portals": summary,
    }, indent=2), encoding="utf-8")
    log.info("summary at %s", summary_path)
    return 0 if overall_ok else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
```

- [ ] **Step 2: Run the demo against real data**

```bash
python scripts/run_normalization_demo.py --log-level INFO
```

Expected: per-portal summary lines, exit 0, files written under `data/processed/normalization/`.

- [ ] **Step 3: Inspect a sample output**

```bash
find data/processed/normalization -type f -name "*.json" -not -name "_summary.json" | head -1 | xargs python -m json.tool | head -50
```

- [ ] **Step 4: Commit**

```bash
git add scripts/run_normalization_demo.py
git commit -m "Normalization (M22): demo script — normalize every raw artifact on disk."
```

---

## Task 23: Makefile targets

**Files:**
- Modify: `Makefile`

- [ ] **Step 1: Append the new targets and aggregator updates**

In `Makefile`, find the `.PHONY` declaration line (line 6 in the existing file). Replace it with one that includes the new targets:

```make
.PHONY: help env dev-up dev-build dev-down dev-logs prod-up prod-down api-shell web-shell db-migrate db-revision seed test test-api test-web test-packages test-ingestion test-normalization test-integration lint lint-packages lint-ingestion lint-normalization format clean ingest-demo normalize-demo normalize-demo-portal
```

Append after the existing `format` target:

```make
ingest-demo:
	$(LOCAL_PY) scripts/run_ingestion_demo.py

normalize-demo:
	$(LOCAL_PY) scripts/run_normalization_demo.py

normalize-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make normalize-demo-portal portal=lever-palantir" && exit 1)
	$(LOCAL_PY) scripts/run_normalization_demo.py --portal $(portal)

test-normalization:
	cd packages/normalization && $(LOCAL_PY) -m pytest

lint-normalization:
	cd packages/normalization && $(LOCAL_PY) -m ruff check .
	cd packages/normalization && $(LOCAL_PY) -m pylint src/jobfitengine_normalization tests
```

Replace the existing `test-packages: test-ingestion` line with:
```make
test-packages: test-ingestion test-normalization
```

Replace the existing `lint-packages: lint-ingestion` line with:
```make
lint-packages: lint-ingestion lint-normalization
```

Update the help target to mention the new commands. In the `help:` block, add these lines under the `Quality:` and a new `Demos:` section (right after the existing `format` line):

```make
	@echo ""
	@echo "Demos (host Python, no Docker, no Postgres):"
	@echo "  make ingest-demo                           Scrape every enabled portal into data/raw/ingestion"
	@echo "  make normalize-demo                        Normalize every raw artifact under data/raw/ingestion"
	@echo "  make normalize-demo-portal portal=<id>     Same, restricted to one portal"
```

And in the `Quality:` section of `help:`, add:
```make
	@echo "  make test-normalization   Run normalization package tests"
```

- [ ] **Step 2: Smoke-test the targets**

```bash
make help | grep -E "normalize|ingest"
make test-normalization
make lint-normalization
make normalize-demo
```

Expected: `make help` shows the new targets; tests pass; lint passes; demo exits 0.

- [ ] **Step 3: Commit**

```bash
git add Makefile
git commit -m "Normalization (M23): make targets (normalize-demo, ingest-demo, test/lint-normalization)."
```

---

## Task 24: End-to-end integration test

Mirrors `tests/integration/test_ingestion_e2e.py`. Runs against the dev compose stack (Postgres + MinIO).

**Files:**
- Create: `tests/integration/test_normalization_e2e.py`

- [ ] **Step 1: Inspect the existing ingestion E2E test for shape**

```bash
sed -n '1,80p' /home/wjoane/Workspace/prototype/jobfitengine/tests/integration/test_ingestion_e2e.py 2>/dev/null || echo "no existing E2E file"
```

- [ ] **Step 2: Write the test**

```python
# tests/integration/test_normalization_e2e.py
"""End-to-end normalization against Postgres + MinIO.

Skips unless ``NORMALIZATION_INTEGRATION_TEST=1`` *and* the dev compose
services are reachable. Run with:

    make dev-up
    INGESTION_INTEGRATION_TEST=1 NORMALIZATION_INTEGRATION_TEST=1 make test-integration
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.models import canonical, ingestion as ing
from app.services.normalization import NormalizationService
from jobfitengine_normalization import NormalizationPipeline, load_normalization_configs

pytestmark = pytest.mark.skipif(
    os.environ.get("NORMALIZATION_INTEGRATION_TEST") != "1",
    reason="set NORMALIZATION_INTEGRATION_TEST=1 to run",
)


@pytest.fixture(scope="module")
def engine():
    url = os.environ.get(
        "POSTGRES_URL",
        "postgresql+psycopg://jobfit:jobfit@localhost:5432/jobfit_test",
    )
    eng = create_engine(url)
    cfg = Config()
    cfg.set_main_option("script_location", "apps/api/alembic")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    yield eng
    command.downgrade(cfg, "base")
    eng.dispose()


def test_normalization_e2e_against_postgres(engine, tmp_path: Path) -> None:
    Local = sessionmaker(engine)
    with Local() as s:
        portal = ing.IngestionPortal(portal_id="lever-palantir", name="Lever Palantir")
        s.add(portal); s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id, external_id="abc-e2e",
            canonical_url="https://x/abc-e2e", listing_url="https://x/abc-e2e",
        )
        s.add(listing); s.flush()

        raw = {
            "schema_version": 1,
            "portal_id": "lever-palantir",
            "external_id": "abc-e2e",
            "canonical_url": "https://x/abc-e2e",
            "content_hash": "sha256:e2e",
            "fetched_at": "2026-05-16T13:08:12Z",
            "raw": {
                "title": "Staff Engineer", "company": "Palantir",
                "description_html": "<p>desc</p>",
                "apply_url": "https://x/apply", "posted_at": 1776177179312,
                "location": "Seattle, WA", "commitment": "Full-time",
            },
        }
        raw_path = tmp_path / "raw.json"
        raw_path.write_text(json.dumps(raw))

        snap = ing.RawListingSnapshot(
            portal_uid=portal.id, source_listing_ref_uid=listing.id,
            driver="json_api", storage_key=str(raw_path),
            content_hash="sha256:e2e",
            fetched_at=datetime.now(tz=timezone.utc),
        )
        s.add(snap)
        norm_job = ing.NormalizerJob(
            portal_uid=portal.id, source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snap.id,
        )
        s.add(norm_job); s.commit()

        configs = load_normalization_configs("config/portals.example.yml")
        pipeline = NormalizationPipeline(normalizer_version="0.1.0")
        nv = pipeline.run(envelope=raw, config=configs["lever-palantir"])

        NormalizationService(s).persist(
            nv=nv, normalizer_job_uid=norm_job.id, raw_snapshot_uid=snap.id,
        )

        versions = s.scalars(select(canonical.JobVersion)).all()
        assert len(versions) == 1
        assert versions[0].title == "Staff Engineer"
        assert versions[0].is_current is True
```

- [ ] **Step 3: Smoke-test (assuming compose stack is up)**

```bash
make dev-up
NORMALIZATION_INTEGRATION_TEST=1 make test-integration
```

Expected: PASS. Skipped when the env var is unset.

- [ ] **Step 4: Commit**

```bash
git add tests/integration/test_normalization_e2e.py
git commit -m "Normalization (M24): end-to-end integration test against Postgres."
```

---

## Task 25: Component README + docs cross-links

**Files:**
- Create: `docs/components/normalization/README.md`
- Modify: `docs/database-schema.md` (add the new tables to the listing)
- Modify: `TREE.md` (regenerate the tree)

- [ ] **Step 1: Write the component README**

```markdown
# Normalization

## Role

Consumes raw scraped envelopes produced by [ingestion](../ingestion/README.md) and emits canonical, query-ready job records.

The pipeline is deterministic-first (JSON path → HTML → regex → enum mapping → heuristic), with LLM enrichment explicitly deferred to a later iteration.

## Boundary

```text
raw_listing_snapshots (ingestion)
  -> normalizer_jobs (outbox)
  -> NormalizationPipeline           (packages/normalization, SQLAlchemy-free)
  -> NormalizedJobVersion (Pydantic)
  -> NormalizationService            (apps/api/app/services/normalization, SQLAlchemy)
  -> companies / jobs / job_versions / job_locations / job_languages
```

## Per-portal configuration

The pipeline is configured per portal via a `normalization:` block inside each portal entry of `config/portals.example.yml`. See the design spec for the full field-mapping reference:

- [`docs/superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md`](../../superpowers/specs/2026-05-16-extraction-normalization-mvp-design.md)

## Developer workflow

```bash
# 1. Scrape raw data (if not already done)
make ingest-demo

# 2. Normalize every artifact on disk to data/processed/normalization/
make normalize-demo

# 3. Inspect the per-portal summary
cat data/processed/normalization/_summary.json | jq .

# 4. Tests
make test-normalization
```

## Idempotency & versioning

- `(job_id, content_hash)` is UNIQUE on `job_versions`. Re-running the same `normalizer_jobs` row is a no-op.
- `is_current=true` is enforced on at most one version per job (partial unique index).
- Bumping `NORMALIZER_VERSION` and re-queuing all `normalizer_jobs` produces a new version row per snapshot *only if the output changes*.

## Deferred work

- LLM fallback extractor: `packages/normalization/src/jobfitengine_normalization/extractors/llm.py` is a stub.
- Taxonomy canonicalization for `category` / `skills` / `team` / `department`: tracked separately.
- Postgres FTS / `tsvector` for non-RAG keyword search: tracked separately.
```

- [ ] **Step 2: Append to `docs/database-schema.md`**

Update the "Core entities" table to add (after `job_source_links`):

```markdown
| `companies` | Deduplicated employers, FK target for `jobs`. |
| `job_locations` | Multi-valued locations per job version. |
| `job_languages` | Per-language requirements (CEFR levels). |
```

- [ ] **Step 3: Regenerate `TREE.md`**

```bash
\
  ( echo '# Repository tree'; echo; echo '```text'; \
    find . -type f -not -path "./.git/*" -not -path "./.venv/*" \
      -not -path "./node_modules/*" -not -path "./data/*" \
      -not -path "*.pyc" -not -path "*/__pycache__/*" \
      -not -path "*/.pytest_cache/*" -not -path "*/.ruff_cache/*" \
      | sed 's|^\./||' | sort; \
    echo '```' ) > TREE.md
```

- [ ] **Step 4: Commit**

```bash
git add docs/components/normalization/README.md docs/database-schema.md TREE.md
git commit -m "Normalization (M25): component README + docs cross-links."
```

---

## Final verification

After all 25 tasks land, run the complete suite:

```bash
# Package tests (no DB)
make test-normalization

# API tests (SQLite)
make test-api

# End-to-end (Postgres + MinIO compose stack)
make dev-up
INGESTION_INTEGRATION_TEST=1 NORMALIZATION_INTEGRATION_TEST=1 make test-integration

# Lint
make lint-normalization

# Demo
make ingest-demo
make normalize-demo
jq '.portals | to_entries | .[] | {portal: .key, completed: .value.completed, partial: .value.partial, failed: .value.failed}' \
  data/processed/normalization/_summary.json
```

Definition of done (from the spec §13):
- All migrations apply cleanly forward and backward.
- Pydantic contracts validate against every portal's fixtures.
- The 7 sample raw artifacts each normalize to a valid `job_versions` row (modulo declared `extraction_errors`).
- `make normalize-demo` exits 0 against the current `data/raw/ingestion/` snapshot.
- `make test-normalization` passes.
- The component README and docs cross-links are updated.
- No unit test contacts a real LLM provider.
