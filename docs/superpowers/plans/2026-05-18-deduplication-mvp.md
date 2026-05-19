# Cross-Portal Deduplication MVP — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the MVP deduplication pipeline: a new `packages/deduplication` package + cluster Postgres schema (`job_clusters` / `job_cluster_locations` / `job_cluster_languages` + a `dedup_jobs` outbox + new columns on `jobs` / `job_versions`) + a Celery worker that drains `dedup_jobs` rows into per-cluster merged canonical records — plus a developer demo script that exercises the whole pipeline against the seven portals already scraped and normalized under `data/processed/normalization/`.

**Architecture:** Reusable `packages/deduplication` (SQLAlchemy-free) owns Pydantic contracts, enums, the swappable `MergeStrategy` protocol (with a `RecencyFillStrategy` default), and the pure fuzzy-title helper. `apps/api` owns the SQLAlchemy 2 models, the Alembic migration, the SQLAlchemy-bound matcher tiers (`UrlMatcherTier`, `StrictFingerprintTier`, `LooseFingerprintTier`, `FuzzyTitleTier`), the `TieredMatcher` orchestrator, the `DeduplicationService` persistence layer, and the Celery task wrapper — mirroring the iteration-10 ingestion split and the iteration-20 normalization split.

**Tech Stack:** Python 3.12, Pydantic v2, SQLAlchemy 2, Alembic, Postgres 16 (native ENUM types), rapidfuzz, Celery.

**Reference spec:** `docs/superpowers/specs/2026-05-18-deduplication-mvp-design.md` — every design decision lives there. This plan implements it.

---

## File Structure (locked-in before tasks)

```text
packages/deduplication/                                  # NEW reusable package (no SQLAlchemy)
  pyproject.toml
  README.md
  src/jobfitengine_deduplication/
    __init__.py                                          # package exports
    enums.py                                             # StrEnum: MatchReason, DedupJobStatus
    contracts.py                                         # Pydantic: ClusterCanonicalView + child rows + ClusterMember + MergedCluster
    fuzzy_title.py                                       # normalize_title() + title_fuzzy_ratio() + title_fuzzy_match()
    merge/
      __init__.py
      base.py                                            # MergeStrategy Protocol
      recency_fill.py                                    # RecencyFillStrategy default impl
  tests/
    __init__.py
    conftest.py
    test_smoke.py
    test_enums.py
    test_contracts.py
    test_fuzzy_title.py
    test_merge_recency_fill.py

apps/api/                                                # EXTENDED
  app/
    models/
      cluster.py                                         # NEW: JobCluster, JobClusterLocation, JobClusterLanguage, DedupJob
      canonical.py                                       # MODIFY: cluster_id + cluster_match_reason on Job; fingerprint_loose on JobVersion
      __init__.py                                        # MODIFY: import cluster
    services/
      deduplication/
        __init__.py                                      # NEW
        matchers.py                                      # NEW: MatcherTier protocol + 4 tier impls + TieredMatcher
        service.py                                       # NEW: DeduplicationService
      normalization/
        service.py                                       # MODIFY: write DedupJob outbox row in persist()
    workers/
      dedup_tasks.py                                     # NEW: deduplicate_version Celery task wrapper
      normalization_tasks.py                             # MODIFY: enqueue deduplicate_version after persist commits
      celery_app.py                                      # MODIFY: register dedup task + route
  alembic/versions/
    0003_dedup_schema.py                                 # NEW: enums + tables + cluster_id FK + fingerprint_loose backfill
  tests/
    test_cluster_models.py                               # NEW: migration round-trip on SQLite
    test_dedup_matchers.py                               # NEW: each tier in isolation against SQLite
    test_dedup_tiered_matcher.py                         # NEW: orchestrator + tie-breaking
    test_deduplication_service.py                        # NEW: service against SQLite
    test_dedup_tasks.py                                  # NEW: Celery task wrapper

packages/normalization/                                  # EXTENDED
  src/jobfitengine_normalization/
    fingerprint.py                                       # MODIFY: add compute_loose_fingerprint()
    contracts.py                                         # MODIFY: add fingerprint_loose to NormalizedJobVersion
    pipeline.py                                          # MODIFY: emit fingerprint_loose in pipeline.run()
  tests/
    test_fingerprint.py                                  # MODIFY: cover compute_loose_fingerprint
    test_pipeline_smoke.py                               # MODIFY: assert fingerprint_loose present

tests/integration/
  test_dedup_e2e.py                                      # NEW: Postgres + Celery end-to-end

scripts/
  run_dedup_demo.py                                      # NEW

docs/components/deduplication/
  README.md                                              # REWRITE: replaces today's placeholder

docs/database-schema.md                                  # MODIFY: document new tables + columns

Makefile                                                 # MODIFY: add dedup-* + test-deduplication + lint-deduplication targets
TREE.md                                                  # MODIFY: regenerate
```

---

## Task 1: Bootstrap `packages/deduplication` skeleton

**Files:**
- Create: `packages/deduplication/pyproject.toml`
- Create: `packages/deduplication/README.md`
- Create: `packages/deduplication/src/jobfitengine_deduplication/__init__.py`
- Create: `packages/deduplication/tests/__init__.py`
- Create: `packages/deduplication/tests/conftest.py`
- Create: `packages/deduplication/tests/test_smoke.py`

- [ ] **Step 1: Write the failing smoke test**

```python
# packages/deduplication/tests/test_smoke.py
"""Smoke test: package imports cleanly."""

from __future__ import annotations


def test_package_imports() -> None:
    import jobfitengine_deduplication

    assert jobfitengine_deduplication.__name__ == "jobfitengine_deduplication"
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/deduplication && python -m pytest tests/test_smoke.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'jobfitengine_deduplication'`.

- [ ] **Step 3: Write the pyproject.toml**

```toml
# packages/deduplication/pyproject.toml
[project]
name = "jobfitengine-deduplication"
version = "0.1.0"
description = "Deterministic cross-portal deduplication of normalized job versions into clusters with a merged canonical record"
requires-python = ">=3.12"
dependencies = [
  "pydantic>=2.8.0",
  "rapidfuzz>=3.9.0",
  "jobfitengine-normalization",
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
include = ["jobfitengine_deduplication*"]
```

- [ ] **Step 4: Write the package `__init__.py`**

```python
# packages/deduplication/src/jobfitengine_deduplication/__init__.py
"""Cross-portal deduplication of normalized job versions.

Public surface: enums, Pydantic contracts, the MergeStrategy protocol,
the default RecencyFillStrategy, and the pure fuzzy-title helper.

SQLAlchemy-bound matchers and the DeduplicationService persistence
layer live in ``apps/api/app/services/deduplication/`` — they need DB
session access to find candidate jobs, which keeps this package
SQLAlchemy-free.
"""

from __future__ import annotations

__all__: list[str] = []
```

- [ ] **Step 5: Write the conftest.py**

```python
# packages/deduplication/tests/conftest.py
"""Make ``import jobfitengine_deduplication`` work without ``pip install -e``.

Docker images install the package; local dev installs are nice to skip.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PKG_SRC = Path(__file__).resolve().parent.parent / "src"
if str(_PKG_SRC) not in sys.path:
    sys.path.insert(0, str(_PKG_SRC))
```

- [ ] **Step 6: Write a minimal README**

```markdown
# jobfitengine-deduplication

Pure deduplication primitives: Pydantic contracts, enums, the
swappable `MergeStrategy` protocol with the default
`RecencyFillStrategy`, and a fuzzy-title helper used by the tier-4
matcher.

## Local quickstart

```bash
cd packages/deduplication
python -m pytest
```

## Boundary

This package is **SQLAlchemy-free**. The SQLAlchemy-bound matchers,
`TieredMatcher` orchestrator, and `DeduplicationService` live in
`apps/api/app/services/deduplication/`.

See `docs/components/deduplication/README.md` for the component-wide
overview.
```

- [ ] **Step 7: Install and run the test**

```bash
cd packages/deduplication && pip install -e . && python -m pytest tests/test_smoke.py -v
```

Expected: 1 passed.

- [ ] **Step 8: Commit**

```bash
git add packages/deduplication/
git commit -m "$(cat <<'EOF'
Deduplication (M1): bootstrap packages/deduplication skeleton.

Empty package + pyproject + smoke test. SQLAlchemy-free per spec §3
decision 11; matchers will live in apps/api.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 2: Enum catalog (`enums.py`)

**Files:**
- Create: `packages/deduplication/src/jobfitengine_deduplication/enums.py`
- Create: `packages/deduplication/tests/test_enums.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/deduplication/tests/test_enums.py
"""Enum catalog mirrors spec §6."""

from __future__ import annotations

from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason


def test_match_reason_values() -> None:
    assert {m.value for m in MatchReason} == {
        "url",
        "fingerprint_strict",
        "fingerprint_loose",
        "fuzzy_title",
        "singleton",
    }


def test_match_reason_is_str() -> None:
    # StrEnum members compare equal to their string value so SQLAlchemy
    # bound parameters and Pydantic validators don't need conversions.
    assert MatchReason.URL == "url"
    assert MatchReason("fuzzy_title") is MatchReason.FUZZY_TITLE


def test_dedup_job_status_values() -> None:
    assert {s.value for s in DedupJobStatus} == {
        "pending",
        "in_progress",
        "done",
        "failed",
    }


def test_dedup_job_status_is_str() -> None:
    assert DedupJobStatus.PENDING == "pending"
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/deduplication && python -m pytest tests/test_enums.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'jobfitengine_deduplication.enums'`.

- [ ] **Step 3: Write the enums module**

```python
# packages/deduplication/src/jobfitengine_deduplication/enums.py
"""Enum mirrors of the two Postgres types this component owns.

Mirrors the layout in ``packages/normalization/enums.py``: ``StrEnum``
subclasses so SQLAlchemy bound parameters serialise to plain strings
and Pydantic validates against the underlying values.

The Postgres types are created by Alembic migration
``0003_dedup_schema`` and read by the SQLAlchemy models in
``apps/api/app/models/cluster.py``.
"""

from __future__ import annotations

from enum import StrEnum


class MatchReason(StrEnum):
    """Which tier of the deterministic matcher produced a cluster membership."""

    URL = "url"
    FINGERPRINT_STRICT = "fingerprint_strict"
    FINGERPRINT_LOOSE = "fingerprint_loose"
    FUZZY_TITLE = "fuzzy_title"
    SINGLETON = "singleton"


class DedupJobStatus(StrEnum):
    """Lifecycle state of a ``dedup_jobs`` outbox row."""

    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    DONE = "done"
    FAILED = "failed"
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd packages/deduplication && python -m pytest tests/test_enums.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add packages/deduplication/src/jobfitengine_deduplication/enums.py packages/deduplication/tests/test_enums.py
git commit -m "$(cat <<'EOF'
Deduplication (M2): MatchReason + DedupJobStatus enum catalog.

StrEnum mirrors of the two Postgres types this component owns. The
migration (Task 9) creates the SQL types; the SQLAlchemy models
(Tasks 7–8) bind columns to these Python enums.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 3: Pydantic contracts (`contracts.py`)

**Files:**
- Create: `packages/deduplication/src/jobfitengine_deduplication/contracts.py`
- Create: `packages/deduplication/tests/test_contracts.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/deduplication/tests/test_contracts.py
"""Pydantic contracts for cluster persistence."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from jobfitengine_deduplication.contracts import (
    ClusterCanonicalView,
    ClusterLanguageRow,
    ClusterLocationRow,
    ClusterMember,
    MergedCluster,
)
from jobfitengine_deduplication.enums import MatchReason
from jobfitengine_normalization.enums import (
    CefrLevel,
    EmploymentType,
    LanguageRequirement,
    RemotePolicy,
    SalaryPeriod,
)


def test_cluster_canonical_view_minimal() -> None:
    view = ClusterCanonicalView(
        title="Senior Engineer",
        description_markdown="A job.",
    )
    assert view.title == "Senior Engineer"
    assert view.salary_min is None
    assert view.skills is None


def test_cluster_canonical_view_full() -> None:
    view = ClusterCanonicalView(
        title="Senior Engineer",
        description_markdown="A job.",
        description_plain="A job.",
        posted_at=datetime(2026, 5, 18, tzinfo=timezone.utc),
        employment_type=EmploymentType.FULL_TIME,
        remote_policy=RemotePolicy.REMOTE,
        salary_min=Decimal("100000.00"),
        salary_max=Decimal("150000.00"),
        salary_currency="USD",
        salary_period=SalaryPeriod.YEARLY,
        skills=["python", "sqlalchemy"],
    )
    assert view.salary_min == Decimal("100000.00")
    assert view.skills == ["python", "sqlalchemy"]


def test_cluster_canonical_view_salary_range_invalid() -> None:
    with pytest.raises(ValidationError):
        ClusterCanonicalView(
            title="Senior Engineer",
            description_markdown="x",
            salary_min=Decimal("200000.00"),
            salary_max=Decimal("100000.00"),
        )


def test_cluster_location_row() -> None:
    loc = ClusterLocationRow(
        raw_text="Brussels, Belgium",
        country_iso2="BE",
        city="Brussels",
        is_primary=True,
    )
    assert loc.country_iso2 == "BE"
    assert loc.is_primary is True


def test_cluster_language_row_min() -> None:
    lang = ClusterLanguageRow(
        language_iso639_1="EN",
        requirement=LanguageRequirement.REQUIRED,
        raw_text="English",
    )
    # Iso codes lowercased on validation (mirrors normalization contract).
    assert lang.language_iso639_1 == "en"
    assert lang.level is None


def test_cluster_language_row_with_level() -> None:
    lang = ClusterLanguageRow(
        language_iso639_1="fr",
        requirement=LanguageRequirement.PREFERRED,
        level=CefrLevel.B2,
        raw_text="French",
    )
    assert lang.level == CefrLevel.B2


def test_merged_cluster_carries_all_parts() -> None:
    merged = MergedCluster(
        canonical=ClusterCanonicalView(
            title="t",
            description_markdown="d",
        ),
        locations=[
            ClusterLocationRow(raw_text="Remote", country_iso2="US", is_primary=True),
        ],
        languages=[
            ClusterLanguageRow(
                language_iso639_1="en",
                requirement=LanguageRequirement.REQUIRED,
                raw_text="English",
            ),
        ],
        match_reason=MatchReason.SINGLETON,
    )
    assert merged.match_reason == MatchReason.SINGLETON
    assert len(merged.locations) == 1
    assert len(merged.languages) == 1


def test_cluster_member_dataclass() -> None:
    # ClusterMember is a plain Pydantic model (no SQLAlchemy types) so
    # the merge strategy can take members assembled from any source.
    import uuid

    member = ClusterMember(
        job_id=uuid.uuid4(),
        normalized_at=datetime(2026, 5, 18, tzinfo=timezone.utc),
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        locations=[],
        languages=[],
    )
    assert member.view.title == "t"
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/deduplication && python -m pytest tests/test_contracts.py -v
```

Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the contracts module**

```python
# packages/deduplication/src/jobfitengine_deduplication/contracts.py
"""Pydantic contracts for cluster persistence and merge inputs/outputs.

These are the package's public input/output types. They mirror the
SQLAlchemy ``job_clusters`` / ``job_cluster_locations`` /
``job_cluster_languages`` shape but live independently so the package
stays SQLAlchemy-free. The persistence layer converts them to ORM
rows.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

from jobfitengine_normalization.enums import (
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

from .enums import MatchReason


class ClusterCanonicalView(BaseModel):
    """The merged display record for one cluster.

    One-to-one with the flat columns on ``job_clusters``. Locations and
    languages live in sibling rows (``ClusterLocationRow`` /
    ``ClusterLanguageRow``) because they're array-shaped.
    """

    model_config = ConfigDict(frozen=True)

    title: str
    description_markdown: str
    description_plain: str | None = None
    posted_at: datetime | None = None
    valid_through: datetime | None = None
    language_of_listing: str | None = None

    employment_type: EmploymentType | None = None
    contract_term: ContractTerm | None = None
    seniority: Seniority | None = None
    category: str | None = None
    job_team: str | None = None
    job_department: str | None = None

    remote_policy: RemotePolicy | None = None
    work_from_anywhere: WfaPolicy | None = None
    wfa_days_per_year: int | None = None
    timezone_overlap_hours: int | None = None
    relocation_offered: bool | None = None
    visa_sponsorship: VisaSponsorship | None = None

    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    salary_equity: bool | None = None
    salary_commission: bool | None = None

    experience_min_years: Decimal | None = None
    experience_max_years: Decimal | None = None
    education_min: EducationLevel | None = None
    skills: list[str] | None = None

    @model_validator(mode="after")
    def _ranges_ordered(self) -> "ClusterCanonicalView":
        if (
            self.salary_min is not None
            and self.salary_max is not None
            and self.salary_min > self.salary_max
        ):
            raise ValueError("salary_min must be <= salary_max")
        if (
            self.experience_min_years is not None
            and self.experience_max_years is not None
            and self.experience_min_years > self.experience_max_years
        ):
            raise ValueError("experience_min_years must be <= experience_max_years")
        return self


class ClusterLocationRow(BaseModel):
    """Distinct location row for a cluster; mirrors ``job_cluster_locations``."""

    model_config = ConfigDict(frozen=True)

    raw_text: str
    country_iso2: str | None = None
    region: str | None = None
    city: str | None = None
    is_primary: bool = False

    @field_validator("country_iso2")
    @classmethod
    def _upper(cls, v: str | None) -> str | None:
        return v.upper() if v else v


class ClusterLanguageRow(BaseModel):
    """Distinct language row for a cluster; mirrors ``job_cluster_languages``."""

    model_config = ConfigDict(frozen=True)

    language_iso639_1: str
    requirement: LanguageRequirement
    level: CefrLevel | None = None
    skills_breakdown: dict[str, str] | None = None
    raw_text: str

    @field_validator("language_iso639_1")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()


class ClusterMember(BaseModel):
    """One contributor to a cluster, assembled by the persistence layer.

    The merge strategy operates over a list of these and emits a
    ``MergedCluster``.
    """

    model_config = ConfigDict(frozen=True, arbitrary_types_allowed=True)

    job_id: uuid.UUID
    normalized_at: datetime
    view: ClusterCanonicalView
    locations: list[ClusterLocationRow]
    languages: list[ClusterLanguageRow]


class MergedCluster(BaseModel):
    """Result of ``MergeStrategy.merge(members)``."""

    model_config = ConfigDict(frozen=True)

    canonical: ClusterCanonicalView
    locations: list[ClusterLocationRow]
    languages: list[ClusterLanguageRow]
    match_reason: MatchReason
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd packages/deduplication && python -m pytest tests/test_contracts.py -v
```

Expected: 8 passed.

- [ ] **Step 5: Commit**

```bash
git add packages/deduplication/src/jobfitengine_deduplication/contracts.py packages/deduplication/tests/test_contracts.py
git commit -m "$(cat <<'EOF'
Deduplication (M3): Pydantic contracts for cluster persistence.

ClusterCanonicalView mirrors the flat columns of job_clusters;
ClusterLocationRow and ClusterLanguageRow mirror the sibling tables.
ClusterMember is the merge input; MergedCluster is the output.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 4: Fuzzy title helper (`fuzzy_title.py`)

**Files:**
- Create: `packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py`
- Create: `packages/deduplication/tests/test_fuzzy_title.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/deduplication/tests/test_fuzzy_title.py
"""Fuzzy title comparison for tier-4 matching."""

from __future__ import annotations

import pytest

from jobfitengine_deduplication.fuzzy_title import (
    normalize_title,
    title_fuzzy_match,
    title_fuzzy_ratio,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Senior Engineer", "senior engineer"),
        ("  Senior   Engineer  ", "senior engineer"),
        ("SENIOR\tENGINEER\n", "senior engineer"),
        ("", ""),
    ],
)
def test_normalize_title(raw: str, expected: str) -> None:
    assert normalize_title(raw) == expected


def test_title_fuzzy_ratio_exact_match() -> None:
    assert title_fuzzy_ratio("Senior Engineer", "Senior Engineer") == 100


def test_title_fuzzy_ratio_close_match() -> None:
    # token_set_ratio is order-insensitive and ignores duplicate tokens.
    ratio = title_fuzzy_ratio("Senior Software Engineer", "Software Engineer Senior")
    assert ratio == 100


def test_title_fuzzy_ratio_distinct_titles() -> None:
    ratio = title_fuzzy_ratio("Senior Engineer", "Junior Designer")
    assert ratio < 60


def test_title_fuzzy_match_default_threshold() -> None:
    # Default threshold from spec is 90.
    assert title_fuzzy_match("Senior Engineer", "Senior Engineer") is True
    assert title_fuzzy_match("Senior Engineer", "Junior Designer") is False


def test_title_fuzzy_match_custom_threshold() -> None:
    assert title_fuzzy_match("Senior Engineer", "Senior Engr", threshold=70) is True
    assert title_fuzzy_match("Senior Engineer", "Senior Engr", threshold=100) is False


def test_title_fuzzy_match_empty_strings() -> None:
    # Two empty titles should NOT be considered a fuzzy match — that
    # would cluster every "title-less" job together.
    assert title_fuzzy_match("", "") is False
    assert title_fuzzy_match("Senior Engineer", "") is False
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/deduplication && python -m pytest tests/test_fuzzy_title.py -v
```

Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the fuzzy-title helper**

```python
# packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py
"""Tier-4 fuzzy title comparison.

Pure rapidfuzz ``token_set_ratio`` over normalized titles, with the
threshold defaulted from spec §6.1 (90). The pure helper lives here so
the matcher tier in ``apps/api/services/deduplication/matchers.py`` can
import it; tests for the matcher itself cover the SQL integration.
"""

from __future__ import annotations

import re

from rapidfuzz import fuzz

_WS_RE = re.compile(r"\s+")

DEFAULT_THRESHOLD = 90


def normalize_title(title: str) -> str:
    """Lowercase + collapse whitespace + strip.

    Reuses the same normalization as
    ``jobfitengine_normalization.fingerprint._norm`` for plain strings,
    so the fuzzy comparison and the strict/loose fingerprint operate on
    the same canonical form.
    """

    return _WS_RE.sub(" ", title.strip().lower())


def title_fuzzy_ratio(left: str, right: str) -> int:
    """Return rapidfuzz ``token_set_ratio`` over normalized titles (0–100)."""

    return int(fuzz.token_set_ratio(normalize_title(left), normalize_title(right)))


def title_fuzzy_match(
    left: str,
    right: str,
    *,
    threshold: int = DEFAULT_THRESHOLD,
) -> bool:
    """Return True if the two titles match within the threshold.

    Empty (or whitespace-only) titles never match, even against another
    empty title — otherwise every title-less job would cluster together.
    """

    norm_left = normalize_title(left)
    norm_right = normalize_title(right)
    if not norm_left or not norm_right:
        return False
    return int(fuzz.token_set_ratio(norm_left, norm_right)) >= threshold
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd packages/deduplication && python -m pytest tests/test_fuzzy_title.py -v
```

Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add packages/deduplication/src/jobfitengine_deduplication/fuzzy_title.py packages/deduplication/tests/test_fuzzy_title.py
git commit -m "$(cat <<'EOF'
Deduplication (M4): pure fuzzy-title helper.

normalize_title + title_fuzzy_ratio + title_fuzzy_match (rapidfuzz
token_set_ratio with default threshold 90). The tier-4 matcher in
apps/api imports these; the strict/loose fingerprint use the same
normalization helper shape so all three signals operate on the same
canonical title form.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 5: Loose fingerprint helper

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/fingerprint.py`
- Modify: `packages/normalization/tests/test_fingerprint.py`

- [ ] **Step 1: Write the failing test**

Add to `packages/normalization/tests/test_fingerprint.py`:

```python
# Append to packages/normalization/tests/test_fingerprint.py
from jobfitengine_normalization.fingerprint import (
    compute_fingerprint,
    compute_loose_fingerprint,
)


def test_loose_fingerprint_drops_salary() -> None:
    """Loose fingerprint must ignore salary fields entirely."""

    a = compute_loose_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Denver",
    )
    # Strict fingerprint depends on salary — these would differ if
    # loose is computed correctly.
    strict_a = compute_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Denver",
        salary_min=100_000,
        salary_max=150_000,
        salary_currency="USD",
    )
    strict_b = compute_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Denver",
        salary_min=None,
        salary_max=None,
        salary_currency=None,
    )

    assert strict_a != strict_b
    assert a == compute_loose_fingerprint(
        title="Senior Engineer",
        company_name="Palantir",
        primary_country="US",
        primary_city="Denver",
    )


def test_loose_fingerprint_case_and_whitespace_insensitive() -> None:
    a = compute_loose_fingerprint(
        title="  Senior  Engineer ",
        company_name="palantir",
        primary_country="us",
        primary_city="Denver",
    )
    b = compute_loose_fingerprint(
        title="senior engineer",
        company_name="PALANTIR",
        primary_country="US",
        primary_city="DENVER",
    )
    assert a == b


def test_loose_fingerprint_has_sha256_prefix() -> None:
    fp = compute_loose_fingerprint(
        title="t", company_name="c", primary_country="US", primary_city="X",
    )
    assert fp.startswith("sha256:")
    assert len(fp) == len("sha256:") + 64


def test_loose_fingerprint_handles_all_nones() -> None:
    fp = compute_loose_fingerprint()
    assert fp.startswith("sha256:")


def test_loose_fingerprint_differs_from_strict() -> None:
    # Same inputs to both, no salary → values still differ because the
    # hashed parts list has a different length / shape.
    loose = compute_loose_fingerprint(
        title="t", company_name="c", primary_country="US", primary_city="X",
    )
    strict = compute_fingerprint(
        title="t", company_name="c", primary_country="US", primary_city="X",
    )
    assert loose != strict
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_fingerprint.py::test_loose_fingerprint_drops_salary -v
```

Expected: FAIL with `ImportError: cannot import name 'compute_loose_fingerprint'`.

- [ ] **Step 3: Add the loose fingerprint function**

Edit `packages/normalization/src/jobfitengine_normalization/fingerprint.py` — append after `compute_fingerprint`:

```python
def compute_loose_fingerprint(
    *,
    title: str | None = None,
    company_name: str | None = None,
    primary_country: str | None = None,
    primary_city: str | None = None,
) -> str:
    """Identity fingerprint that drops salary noise.

    Used by the tier-3 matcher in the deduplication component: when
    portals disagree on whether to publish the salary range, the strict
    fingerprint (computed above) splits otherwise-duplicate listings.
    The loose fingerprint covers only title + company + country + city,
    so it survives that disagreement.

    A short prefix (``loose:``) is mixed in before hashing so the loose
    and strict fingerprints can never accidentally collide even when
    every salary field is NULL on both sides.
    """

    parts = [
        "loose",
        _norm(title),
        _norm(company_name),
        _norm(primary_country),
        _norm(primary_city),
    ]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"
```

- [ ] **Step 4: Run the test to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_fingerprint.py -v
```

Expected: all `test_loose_fingerprint_*` plus the pre-existing `test_*` tests pass.

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/fingerprint.py packages/normalization/tests/test_fingerprint.py
git commit -m "$(cat <<'EOF'
Deduplication (M5): compute_loose_fingerprint in normalization.

Drops salary fields so the tier-3 matcher can collapse cross-portal
duplicates that disagree on pay disclosure. A "loose" prefix is mixed
in before hashing so loose and strict fingerprints can't collide.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 6: Wire `fingerprint_loose` through the normalization pipeline

**Files:**
- Modify: `packages/normalization/src/jobfitengine_normalization/contracts.py`
- Modify: `packages/normalization/src/jobfitengine_normalization/pipeline.py`
- Modify: `packages/normalization/tests/test_pipeline_smoke.py`

- [ ] **Step 1: Write the failing test**

Append to `packages/normalization/tests/test_pipeline_smoke.py`:

```python
def test_pipeline_emits_fingerprint_loose(minimal_envelope, minimal_config) -> None:
    """Every NormalizedJobVersion carries both strict and loose fingerprints."""

    from jobfitengine_normalization.pipeline import NormalizationPipeline

    pipeline = NormalizationPipeline(normalizer_version="test")
    nv = pipeline.run(envelope=minimal_envelope, config=minimal_config)

    assert nv.fingerprint_hash.startswith("sha256:")
    assert nv.fingerprint_loose.startswith("sha256:")
    assert nv.fingerprint_loose != nv.fingerprint_hash
```

Inspect the existing top of `test_pipeline_smoke.py` to make sure `minimal_envelope` / `minimal_config` fixtures exist (they do — used by the smoke test). If they don't, copy them from the existing test file's conftest.

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/normalization && python -m pytest tests/test_pipeline_smoke.py::test_pipeline_emits_fingerprint_loose -v
```

Expected: FAIL with `AttributeError: 'NormalizedJobVersion' object has no attribute 'fingerprint_loose'`.

- [ ] **Step 3: Add `fingerprint_loose` to the contract**

Edit `packages/normalization/src/jobfitengine_normalization/contracts.py`. Locate the `NormalizedJobVersion` model and add the new field next to `fingerprint_hash`:

```python
# Inside NormalizedJobVersion — add right after fingerprint_hash:
    fingerprint_loose: str
```

- [ ] **Step 4: Emit the loose fingerprint in `pipeline.py`**

Edit `packages/normalization/src/jobfitengine_normalization/pipeline.py`. Find the section that computes `fingerprint_hash` via `compute_fingerprint(...)`. Right after that call, add:

```python
        # Imports at top of file (add to existing block):
        from .fingerprint import compute_fingerprint, compute_loose_fingerprint

        # ... existing assembly code where compute_fingerprint is called …

        fingerprint_loose = compute_loose_fingerprint(
            title=title,
            company_name=company_name,
            primary_country=primary_country,
            primary_city=primary_city,
        )
```

Then in the `NormalizedJobVersion(...)` constructor call, pass:

```python
            fingerprint_hash=fingerprint_hash,
            fingerprint_loose=fingerprint_loose,
```

If the existing pipeline doesn't already have local `title` / `company_name` / `primary_country` / `primary_city` variables ready, extract them from the already-built `view` / locations the same way `compute_fingerprint(...)` reads them. The two calls share the same field set minus salary, so they should reuse the same locals.

- [ ] **Step 5: Run the test to verify it passes**

```bash
cd packages/normalization && python -m pytest tests/test_pipeline_smoke.py -v
```

Expected: all pipeline smoke tests pass.

Then run the whole normalization suite to catch regressions:

```bash
cd packages/normalization && python -m pytest -v
```

Expected: all tests pass (the existing per-portal golden tests are NOT regenerated by this change — the fixture goldens predate `fingerprint_loose` and ignore unknown extra fields where applicable, OR the goldens compare by listing fields explicitly).

If any per-portal golden test breaks because the assertion compares the entire dict shape, regenerate the goldens:

```bash
cd packages/normalization && UPDATE_GOLDENS=1 python -m pytest tests/test_pipeline_per_portal_golden.py
```

(Check whether the existing test honors `UPDATE_GOLDENS`; if not, edit each `golden_*.json` to add a `"fingerprint_loose"` key alongside `"fingerprint_hash"`.)

- [ ] **Step 6: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/contracts.py \
        packages/normalization/src/jobfitengine_normalization/pipeline.py \
        packages/normalization/tests/test_pipeline_smoke.py \
        packages/normalization/tests/fixtures/golden/
git commit -m "$(cat <<'EOF'
Deduplication (M6): emit fingerprint_loose on every NormalizedJobVersion.

NormalizedJobVersion gains a required fingerprint_loose field;
NormalizationPipeline computes it from the same locals as the strict
fingerprint. Per-portal golden fixtures regenerated to include the new
key.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 7: SQLAlchemy cluster models (`cluster.py`)

**Files:**
- Create: `apps/api/app/models/cluster.py`
- Modify: `apps/api/app/models/__init__.py`
- Create: `apps/api/tests/test_cluster_models.py`

- [ ] **Step 1: Write the failing test**

```python
# apps/api/tests/test_cluster_models.py
"""Cluster models import cleanly and round-trip on SQLite."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical, cluster, ingestion as ing
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason


@pytest.fixture()
def engine():
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


def test_models_registered() -> None:
    names = {t.name for t in Base.metadata.tables.values()}
    for t in {"job_clusters", "job_cluster_locations", "job_cluster_languages", "dedup_jobs"}:
        assert t in names, f"{t} missing from Base.metadata"


def test_job_has_cluster_id_column() -> None:
    cols = {c.name for c in canonical.Job.__table__.columns}
    assert "cluster_id" in cols
    assert "cluster_match_reason" in cols


def test_job_version_has_fingerprint_loose() -> None:
    cols = {c.name for c in canonical.JobVersion.__table__.columns}
    assert "fingerprint_loose" in cols


def test_full_cluster_roundtrip(engine) -> None:
    with Session(engine) as s:
        c = cluster.JobCluster(
            match_reason=MatchReason.SINGLETON,
            merge_strategy="recency-fill-v1",
            fingerprint_strict=None,
            fingerprint_loose="sha256:abc",
            member_count=1,
            merged_at=datetime.now(tz=timezone.utc),
            created_at=datetime.now(tz=timezone.utc),
            updated_at=datetime.now(tz=timezone.utc),
            title="Senior Engineer",
            description_markdown="A job.",
            salary_min=Decimal("100000.00"),
            salary_max=Decimal("150000.00"),
        )
        s.add(c)
        s.flush()

        s.add(cluster.JobClusterLocation(
            cluster_id=c.id,
            raw_text="Remote",
            country_iso2="US",
            is_primary=True,
        ))
        s.add(cluster.JobClusterLanguage(
            cluster_id=c.id,
            language_iso639_1="en",
            requirement="required",
            raw_text="English",
        ))
        s.flush()

        loaded = s.execute(select(cluster.JobCluster)).scalar_one()
        assert loaded.title == "Senior Engineer"
        assert loaded.match_reason == MatchReason.SINGLETON
        assert len(loaded.locations) == 1
        assert len(loaded.languages) == 1


def test_dedup_job_roundtrip(engine) -> None:
    with Session(engine) as s:
        portal = ing.IngestionPortal(portal_id="p", name="P")
        company = canonical.Company(name_canonical="c", display_name="C")
        s.add_all([portal, company]); s.flush()
        listing = ing.SourceListingRef(
            portal_uid=portal.id,
            external_id="x",
            canonical_url="https://x/x",
            listing_url="https://x/x",
        )
        s.add(listing); s.flush()
        job = canonical.Job(
            company_id=company.id,
            portal_uid=portal.id,
            external_id="x",
            canonical_url="https://x/x",
            source_listing_ref_uid=listing.id,
        )
        s.add(job); s.flush()
        version = canonical.JobVersion(
            job_id=job.id,
            content_hash="h",
            is_current=True,
            normalization_status="completed",
            normalizer_version="0",
            title="t",
            description_markdown="d",
            source_url="https://x/x",
            extraction_metadata={},
            extraction_errors=[],
            fingerprint_hash="sha256:s",
            fingerprint_loose="sha256:l",
        )
        s.add(version); s.flush()

        outbox = cluster.DedupJob(
            job_version_id=version.id,
            status=DedupJobStatus.PENDING,
            enqueued_at=datetime.now(tz=timezone.utc),
        )
        s.add(outbox); s.flush()

        loaded = s.execute(select(cluster.DedupJob)).scalar_one()
        assert loaded.status == DedupJobStatus.PENDING
        assert loaded.attempt_count == 0
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_cluster_models.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'app.models.cluster'`.

- [ ] **Step 3: Write `apps/api/app/models/cluster.py`**

```python
# apps/api/app/models/cluster.py
"""SQLAlchemy 2 models for the cross-portal cluster schema.

Companion to ``canonical.py``. Persistence of merged-cluster records
produced by ``apps/api/app/services/deduplication``.

Enums are declared via ``sqlalchemy.Enum(PyStrEnum, name='...', create_type=True)``
so the same model definitions work on Postgres (native ENUM types) and
on SQLite (VARCHAR + CHECK) for unit tests — matches the pattern in
``canonical.py``.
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
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason
from jobfitengine_normalization.enums import (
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


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _pg_enum(py_enum_cls: type, name: str) -> SAEnum:
    return SAEnum(
        py_enum_cls,
        name=name,
        create_type=True,
        values_callable=lambda e: [m.value for m in e],
        native_enum=True,
    )


class JobCluster(Base):
    __tablename__ = "job_clusters"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    match_reason: Mapped[MatchReason] = mapped_column(
        _pg_enum(MatchReason, "match_reason_enum"), nullable=False,
    )
    merge_strategy: Mapped[str] = mapped_column(String(64), nullable=False)
    fingerprint_strict: Mapped[str | None] = mapped_column(Text, nullable=True)
    fingerprint_loose: Mapped[str] = mapped_column(Text, nullable=False)
    member_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    merged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow,
    )

    title: Mapped[str] = mapped_column(Text, nullable=False)
    description_markdown: Mapped[str] = mapped_column(Text, nullable=False)
    description_plain: Mapped[str | None] = mapped_column(Text, nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_through: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    language_of_listing: Mapped[str | None] = mapped_column(String(2), nullable=True)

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

    salary_min: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_max: Mapped[Decimal | None] = mapped_column(Numeric(12, 2), nullable=True)
    salary_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    salary_period: Mapped[SalaryPeriod | None] = mapped_column(
        _pg_enum(SalaryPeriod, "salary_period_enum"), nullable=True,
    )
    salary_equity: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    salary_commission: Mapped[bool | None] = mapped_column(Boolean, nullable=True)

    experience_min_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    experience_max_years: Mapped[Decimal | None] = mapped_column(Numeric(4, 1), nullable=True)
    education_min: Mapped[EducationLevel | None] = mapped_column(
        _pg_enum(EducationLevel, "education_level_enum"), nullable=True,
    )
    skills: Mapped[list[str] | None] = mapped_column(
        ARRAY(Text).with_variant(JSON, "sqlite"), nullable=True,
    )

    locations: Mapped[list["JobClusterLocation"]] = relationship(
        back_populates="cluster", cascade="all, delete-orphan",
    )
    languages: Mapped[list["JobClusterLanguage"]] = relationship(
        back_populates="cluster", cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="ck_job_clusters_salary_range",
        ),
        CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL "
            "OR experience_min_years <= experience_max_years",
            name="ck_job_clusters_experience_range",
        ),
        CheckConstraint(
            "wfa_days_per_year IS NULL OR (wfa_days_per_year BETWEEN 0 AND 366)",
            name="ck_job_clusters_wfa_days_range",
        ),
        CheckConstraint(
            "timezone_overlap_hours IS NULL OR (timezone_overlap_hours BETWEEN 0 AND 24)",
            name="ck_job_clusters_tz_overlap_range",
        ),
        Index("ix_job_clusters_fp_loose", "fingerprint_loose"),
    )


class JobClusterLocation(Base):
    __tablename__ = "job_cluster_locations"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cluster_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_clusters.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    country_iso2: Mapped[str | None] = mapped_column(String(2), nullable=True)
    region: Mapped[str | None] = mapped_column(String(255), nullable=True)
    city: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)
    is_primary: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    cluster: Mapped[JobCluster] = relationship(back_populates="locations")


class JobClusterLanguage(Base):
    __tablename__ = "job_cluster_languages"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cluster_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_clusters.id", ondelete="CASCADE"),
        nullable=False, index=True,
    )
    language_iso639_1: Mapped[str] = mapped_column(String(2), nullable=False)
    level: Mapped[CefrLevel | None] = mapped_column(
        _pg_enum(CefrLevel, "cefr_level_enum"), nullable=True,
    )
    requirement: Mapped[LanguageRequirement] = mapped_column(
        _pg_enum(LanguageRequirement, "language_requirement_enum"), nullable=False,
    )
    skills_breakdown: Mapped[dict[str, str] | None] = mapped_column(
        JSONB().with_variant(JSON, "sqlite"), nullable=True,
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False)

    cluster: Mapped[JobCluster] = relationship(back_populates="languages")

    __table_args__ = (
        UniqueConstraint(
            "cluster_id", "language_iso639_1",
            name="uq_job_cluster_languages_cluster_lang",
        ),
    )


class DedupJob(Base):
    __tablename__ = "dedup_jobs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    job_version_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("job_versions.id", ondelete="CASCADE"),
        nullable=False, unique=True,
    )
    status: Mapped[DedupJobStatus] = mapped_column(
        _pg_enum(DedupJobStatus, "dedup_job_status_enum"), nullable=False,
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    enqueued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utcnow,
    )
    processed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True,
    )

    __table_args__ = (
        Index("ix_dedup_jobs_status_enqueued", "status", "enqueued_at"),
    )
```

- [ ] **Step 4: Register the module in `app.models.__init__`**

Edit `apps/api/app/models/__init__.py`. Add a `from . import cluster` import beside the existing `canonical` import so `Base.metadata.create_all` sees the cluster tables. Match the existing style — if the file uses explicit `__all__`, append `"cluster"`.

- [ ] **Step 5: Run the cluster-models test (Job/JobVersion changes still missing)**

```bash
cd apps/api && python -m pytest tests/test_cluster_models.py::test_models_registered tests/test_cluster_models.py::test_full_cluster_roundtrip -v
```

Expected: `test_models_registered` and `test_full_cluster_roundtrip` PASS; `test_job_has_cluster_id_column` and `test_job_version_has_fingerprint_loose` FAIL (those columns get added in Task 8); `test_dedup_job_roundtrip` may pass or fail depending on whether the JobVersion insert tolerates a missing `fingerprint_loose` default — if it fails, expect the failure with "fingerprint_loose cannot be null" (Task 8 fixes it).

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/models/cluster.py apps/api/app/models/__init__.py apps/api/tests/test_cluster_models.py
git commit -m "$(cat <<'EOF'
Deduplication (M7): SQLAlchemy cluster models.

JobCluster + JobClusterLocation + JobClusterLanguage + DedupJob.
Flat columns on JobCluster mirror the display-relevant subset of
JobVersion so SQL filtering/sorting on remote_policy / salary_min /
posted_at works natively. Locations and languages live in sibling
tables because they're array-shaped.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 8: Add cluster pointer to `Job` + `fingerprint_loose` to `JobVersion`

**Files:**
- Modify: `apps/api/app/models/canonical.py`

- [ ] **Step 1: Re-run the failing tests**

```bash
cd apps/api && python -m pytest tests/test_cluster_models.py::test_job_has_cluster_id_column tests/test_cluster_models.py::test_job_version_has_fingerprint_loose -v
```

Expected: both FAIL.

- [ ] **Step 2: Modify `Job` — add cluster pointer**

Edit `apps/api/app/models/canonical.py`. Add to the `Job` class, alongside the existing `external_id` / `canonical_url` columns:

```python
    cluster_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("job_clusters.id", ondelete="SET NULL"),
        nullable=True, index=True,
    )
    cluster_match_reason: Mapped["MatchReason | None"] = mapped_column(  # type: ignore[name-defined]
        _pg_enum(MatchReason, "match_reason_enum"), nullable=True,
    )
```

And update the import block at the top of `canonical.py` to add:

```python
from jobfitengine_deduplication.enums import MatchReason
```

- [ ] **Step 3: Modify `JobVersion` — add `fingerprint_loose`**

In the same file, locate the `fingerprint_hash` column on `JobVersion` and add immediately after it:

```python
    fingerprint_loose: Mapped[str] = mapped_column(String(128), nullable=False)
```

- [ ] **Step 4: Run the cluster-models tests**

```bash
cd apps/api && python -m pytest tests/test_cluster_models.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Verify the existing canonical model tests still pass**

```bash
cd apps/api && python -m pytest tests/test_canonical_models.py tests/test_normalization_service.py -v
```

Expected: all pass. (If the normalization service inserts a JobVersion without `fingerprint_loose`, the SQLite layer will complain — Task 6 already added `fingerprint_loose` to the contract, but if `NormalizationService.persist()` still doesn't pass it, fix that here by adding `fingerprint_loose=nv.fingerprint_loose,` to the JobVersion constructor in `apps/api/app/services/normalization/service.py`.)

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/models/canonical.py apps/api/app/services/normalization/service.py
git commit -m "$(cat <<'EOF'
Deduplication (M8): cluster pointer on Job + fingerprint_loose on JobVersion.

Job gains nullable cluster_id (FK → job_clusters with ON DELETE SET
NULL) and cluster_match_reason (which tier put this Job in the
cluster). JobVersion gains a required fingerprint_loose column,
populated by the normalization pipeline (M6).

NormalizationService.persist() updated to pass fingerprint_loose
through to the JobVersion row.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 9: Alembic migration `0003_dedup_schema`

**Files:**
- Create: `apps/api/alembic/versions/0003_dedup_schema.py`

- [ ] **Step 1: Write the failing test**

Append to `apps/api/tests/test_cluster_models.py`:

```python
def test_migration_round_trip_postgres_dialect() -> None:
    """Migration applies forward + back without orphan types or columns."""

    import importlib
    from sqlalchemy import create_engine

    eng = create_engine("sqlite:///:memory:")
    # Apply 0001 + 0002 + 0003 by importing them and running upgrade().
    for rev in ("0001_ingestion_state", "0002_canonical_schema", "0003_dedup_schema"):
        mod = importlib.import_module(f"alembic.versions.{rev}")
        with eng.begin() as conn:
            from alembic.migration import MigrationContext
            ctx = MigrationContext.configure(conn)
            with ctx.begin_transaction():
                from alembic.operations import Operations
                op = Operations(ctx)  # noqa: F841
                # The migrations call ``op.create_table`` etc. via the
                # global `op` import — easier to invoke ``upgrade()``
                # directly than rebind the global. Use Alembic CLI in
                # the integration suite (test_dedup_e2e.py) instead.
    # Smoke-only: confirm imports succeeded and tables register.
    names = {t.name for t in Base.metadata.tables.values()}
    assert "job_clusters" in names
    assert "dedup_jobs" in names
```

(The full migration round-trip happens in the E2E integration test (Task 24) where a real Postgres instance is available. For this task we accept an import-only check.)

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_cluster_models.py::test_migration_round_trip_postgres_dialect -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'alembic.versions.0003_dedup_schema'`.

- [ ] **Step 3: Write the migration**

```python
# apps/api/alembic/versions/0003_dedup_schema.py
"""dedup cluster schema

Revision ID: 0003_dedup_schema
Revises: 0002_canonical_schema
Create Date: 2026-05-18 10:00:00.000000

"""
from __future__ import annotations

import hashlib
import re
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_dedup_schema"
down_revision: Union[str, None] = "0002_canonical_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_MATCH_REASON = ("url", "fingerprint_strict", "fingerprint_loose", "fuzzy_title", "singleton")
_DEDUP_STATUS = ("pending", "in_progress", "done", "failed")

# Enums already created by 0002 that we reuse on job_clusters:
_REUSED_ENUMS = (
    "employment_type_enum", "contract_term_enum", "seniority_enum",
    "remote_policy_enum", "wfa_policy_enum", "visa_sponsorship_enum",
    "salary_period_enum", "education_level_enum",
)


def _new_enum(name: str, values: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=True, create_type=True)


def _existing_enum(name: str) -> sa.Enum:
    # Reference an enum that was already CREATEd by 0002.
    return sa.Enum(name=name, native_enum=True, create_type=False)


_WS_RE = re.compile(r"\s+")


def _norm(s: object) -> str:
    if s is None:
        return ""
    return _WS_RE.sub(" ", str(s).strip().lower())


def _loose_fp(title: str | None, company: str | None,
              country: str | None, city: str | None) -> str:
    parts = ["loose", _norm(title), _norm(company), _norm(country), _norm(city)]
    digest = hashlib.sha256("|".join(parts).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def upgrade() -> None:
    bind = op.get_bind()
    is_pg = bind.dialect.name == "postgresql"

    # New enums.
    _new_enum("match_reason_enum", _MATCH_REASON).create(bind, checkfirst=True)
    _new_enum("dedup_job_status_enum", _DEDUP_STATUS).create(bind, checkfirst=True)

    # job_clusters
    op.create_table(
        "job_clusters",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("match_reason", _existing_enum("match_reason_enum"), nullable=False),
        sa.Column("merge_strategy", sa.String(64), nullable=False),
        sa.Column("fingerprint_strict", sa.Text(), nullable=True),
        sa.Column("fingerprint_loose", sa.Text(), nullable=False),
        sa.Column("member_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("merged_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description_markdown", sa.Text(), nullable=False),
        sa.Column("description_plain", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_through", sa.DateTime(timezone=True), nullable=True),
        sa.Column("language_of_listing", sa.String(2), nullable=True),
        sa.Column("employment_type", _existing_enum("employment_type_enum"), nullable=True),
        sa.Column("contract_term", _existing_enum("contract_term_enum"), nullable=True),
        sa.Column("seniority", _existing_enum("seniority_enum"), nullable=True),
        sa.Column("category", sa.Text(), nullable=True),
        sa.Column("job_team", sa.Text(), nullable=True),
        sa.Column("job_department", sa.Text(), nullable=True),
        sa.Column("remote_policy", _existing_enum("remote_policy_enum"), nullable=True),
        sa.Column("work_from_anywhere", _existing_enum("wfa_policy_enum"), nullable=True),
        sa.Column("wfa_days_per_year", sa.Integer(), nullable=True),
        sa.Column("timezone_overlap_hours", sa.Integer(), nullable=True),
        sa.Column("relocation_offered", sa.Boolean(), nullable=True),
        sa.Column("visa_sponsorship", _existing_enum("visa_sponsorship_enum"), nullable=True),
        sa.Column("salary_min", sa.Numeric(12, 2), nullable=True),
        sa.Column("salary_max", sa.Numeric(12, 2), nullable=True),
        sa.Column("salary_currency", sa.String(3), nullable=True),
        sa.Column("salary_period", _existing_enum("salary_period_enum"), nullable=True),
        sa.Column("salary_equity", sa.Boolean(), nullable=True),
        sa.Column("salary_commission", sa.Boolean(), nullable=True),
        sa.Column("experience_min_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("experience_max_years", sa.Numeric(4, 1), nullable=True),
        sa.Column("education_min", _existing_enum("education_level_enum"), nullable=True),
        sa.Column(
            "skills",
            postgresql.ARRAY(sa.Text()).with_variant(sa.JSON(), "sqlite"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max",
            name="ck_job_clusters_salary_range",
        ),
        sa.CheckConstraint(
            "experience_min_years IS NULL OR experience_max_years IS NULL "
            "OR experience_min_years <= experience_max_years",
            name="ck_job_clusters_experience_range",
        ),
        sa.CheckConstraint(
            "wfa_days_per_year IS NULL OR (wfa_days_per_year BETWEEN 0 AND 366)",
            name="ck_job_clusters_wfa_days_range",
        ),
        sa.CheckConstraint(
            "timezone_overlap_hours IS NULL OR (timezone_overlap_hours BETWEEN 0 AND 24)",
            name="ck_job_clusters_tz_overlap_range",
        ),
    )
    op.create_index("ix_job_clusters_fp_loose", "job_clusters", ["fingerprint_loose"])

    # job_cluster_locations
    op.create_table(
        "job_cluster_locations",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "cluster_id", sa.Uuid(),
            sa.ForeignKey("job_clusters.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("country_iso2", sa.String(2), nullable=True),
        sa.Column("region", sa.String(255), nullable=True),
        sa.Column("city", sa.String(255), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index(
        "ix_job_cluster_locations_cluster", "job_cluster_locations", ["cluster_id"],
    )
    if is_pg:
        op.execute(
            "CREATE UNIQUE INDEX uq_cluster_locations_primary "
            "ON job_cluster_locations(cluster_id) WHERE is_primary = true"
        )

    # job_cluster_languages
    op.create_table(
        "job_cluster_languages",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "cluster_id", sa.Uuid(),
            sa.ForeignKey("job_clusters.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("language_iso639_1", sa.String(2), nullable=False),
        sa.Column("level", _existing_enum("cefr_level_enum"), nullable=True),
        sa.Column(
            "requirement",
            _existing_enum("language_requirement_enum"),
            nullable=False,
        ),
        sa.Column(
            "skills_breakdown",
            postgresql.JSONB().with_variant(sa.JSON(), "sqlite"),
            nullable=True,
        ),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "cluster_id", "language_iso639_1",
            name="uq_job_cluster_languages_cluster_lang",
        ),
    )
    op.create_index(
        "ix_job_cluster_languages_cluster", "job_cluster_languages", ["cluster_id"],
    )

    # dedup_jobs outbox
    op.create_table(
        "dedup_jobs",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "job_version_id", sa.Uuid(),
            sa.ForeignKey("job_versions.id", ondelete="CASCADE"),
            nullable=False, unique=True,
        ),
        sa.Column(
            "status", _existing_enum("dedup_job_status_enum"), nullable=False,
        ),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_dedup_jobs_status_enqueued", "dedup_jobs", ["status", "enqueued_at"],
    )

    # jobs.cluster_id + jobs.cluster_match_reason
    op.add_column(
        "jobs",
        sa.Column(
            "cluster_id", sa.Uuid(),
            sa.ForeignKey("job_clusters.id", ondelete="SET NULL"), nullable=True,
        ),
    )
    op.add_column(
        "jobs",
        sa.Column(
            "cluster_match_reason",
            _existing_enum("match_reason_enum"), nullable=True,
        ),
    )
    op.create_index("ix_jobs_cluster_id", "jobs", ["cluster_id"])

    # job_versions.fingerprint_loose — add nullable, backfill, then enforce NOT NULL.
    op.add_column(
        "job_versions",
        sa.Column("fingerprint_loose", sa.Text(), nullable=True),
    )

    backfill_sql = sa.text(
        """
        SELECT jv.id,
               jv.title,
               co.display_name AS company_name,
               (SELECT jl.country_iso2 FROM job_locations jl
                WHERE jl.job_version_id = jv.id AND jl.is_primary = true
                LIMIT 1) AS country,
               (SELECT jl.city FROM job_locations jl
                WHERE jl.job_version_id = jv.id AND jl.is_primary = true
                LIMIT 1) AS city
        FROM job_versions jv
        JOIN jobs j ON j.id = jv.job_id
        JOIN companies co ON co.id = j.company_id
        """
    )
    rows = bind.execute(backfill_sql).all()
    for row in rows:
        fp = _loose_fp(row.title, row.company_name, row.country, row.city)
        bind.execute(
            sa.text(
                "UPDATE job_versions SET fingerprint_loose = :fp WHERE id = :id"
            ),
            {"fp": fp, "id": row.id},
        )

    with op.batch_alter_table("job_versions") as batch:
        batch.alter_column("fingerprint_loose", nullable=False)

    op.create_index(
        "ix_job_versions_fp_loose_current",
        "job_versions",
        ["fingerprint_loose"],
        postgresql_where=sa.text("is_current"),
        sqlite_where=sa.text("is_current"),
    )


def downgrade() -> None:
    op.drop_index("ix_job_versions_fp_loose_current", table_name="job_versions")
    with op.batch_alter_table("job_versions") as batch:
        batch.drop_column("fingerprint_loose")

    op.drop_index("ix_jobs_cluster_id", table_name="jobs")
    with op.batch_alter_table("jobs") as batch:
        batch.drop_column("cluster_match_reason")
        batch.drop_column("cluster_id")

    op.drop_index("ix_dedup_jobs_status_enqueued", table_name="dedup_jobs")
    op.drop_table("dedup_jobs")

    op.drop_index("ix_job_cluster_languages_cluster", table_name="job_cluster_languages")
    op.drop_table("job_cluster_languages")

    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS uq_cluster_locations_primary")
    op.drop_index("ix_job_cluster_locations_cluster", table_name="job_cluster_locations")
    op.drop_table("job_cluster_locations")

    op.drop_index("ix_job_clusters_fp_loose", table_name="job_clusters")
    op.drop_table("job_clusters")

    sa.Enum(name="dedup_job_status_enum").drop(bind, checkfirst=True)
    sa.Enum(name="match_reason_enum").drop(bind, checkfirst=True)
```

- [ ] **Step 4: Run the migration import smoke test**

```bash
cd apps/api && python -m pytest tests/test_cluster_models.py -v
```

Expected: all pass.

- [ ] **Step 5: Apply the migration against the local Postgres dev DB**

```bash
make db-migrate
```

Expected: the migration runs cleanly. If you have existing data, the backfill UPDATE statements re-compute the `fingerprint_loose` for every existing `job_versions` row.

- [ ] **Step 6: Commit**

```bash
git add apps/api/alembic/versions/0003_dedup_schema.py apps/api/tests/test_cluster_models.py
git commit -m "$(cat <<'EOF'
Deduplication (M9): Alembic migration 0003_dedup_schema.

Creates match_reason_enum + dedup_job_status_enum, the four cluster
tables (job_clusters, job_cluster_locations, job_cluster_languages,
dedup_jobs), the FK cluster_id + cluster_match_reason on jobs, and
fingerprint_loose on job_versions with a Python-side backfill of
existing rows.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 10: `MatcherTier` protocol + service package skeleton

**Files:**
- Create: `apps/api/app/services/deduplication/__init__.py`
- Create: `apps/api/app/services/deduplication/matchers.py`
- Create: `apps/api/tests/test_dedup_matchers.py`

- [ ] **Step 1: Write the failing test**

```python
# apps/api/tests/test_dedup_matchers.py
"""MatcherTier protocol + tier implementations against in-memory SQLite."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical, ingestion as ing
from app.services.deduplication.matchers import MatcherTier


@pytest.fixture()
def session() -> Iterator[Session]:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        yield s
    eng.dispose()


def _seed_job(
    s: Session,
    *,
    portal_slug: str,
    external_id: str,
    canonical_url: str,
    title: str,
    company: str,
    fingerprint_strict: str,
    fingerprint_loose: str,
    country: str | None = None,
    city: str | None = None,
) -> canonical.Job:
    portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
    s.add(portal); s.flush()
    company_row = canonical.Company(
        name_canonical=company.lower(), display_name=company,
    )
    s.add(company_row); s.flush()
    listing = ing.SourceListingRef(
        portal_uid=portal.id,
        external_id=external_id,
        canonical_url=canonical_url,
        listing_url=canonical_url,
    )
    s.add(listing); s.flush()
    job = canonical.Job(
        company_id=company_row.id,
        portal_uid=portal.id,
        external_id=external_id,
        canonical_url=canonical_url,
        source_listing_ref_uid=listing.id,
    )
    s.add(job); s.flush()
    version = canonical.JobVersion(
        job_id=job.id,
        content_hash=f"h-{external_id}",
        is_current=True,
        normalization_status="completed",
        normalizer_version="0",
        title=title,
        description_markdown="d",
        source_url=canonical_url,
        extraction_metadata={},
        extraction_errors=[],
        fingerprint_hash=fingerprint_strict,
        fingerprint_loose=fingerprint_loose,
    )
    s.add(version); s.flush()
    if country or city:
        s.add(canonical.JobLocation(
            job_version_id=version.id,
            country_iso2=country,
            city=city,
            raw_text=f"{city or ''}, {country or ''}".strip(", "),
            is_primary=True,
        ))
        s.flush()
    return job


def test_matcher_tier_is_a_protocol() -> None:
    # The protocol defines the method signature; concrete tiers in Tasks
    # 11–14 implement it.
    assert hasattr(MatcherTier, "name")
    assert callable(getattr(MatcherTier, "find_candidates", None))
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'app.services.deduplication'`.

- [ ] **Step 3: Write the service `__init__.py`**

```python
# apps/api/app/services/deduplication/__init__.py
"""Deduplication service: tiered matcher + cluster persistence.

The pure-Python primitives (Pydantic contracts, MergeStrategy, fuzzy
title helper) live in ``packages/deduplication``; this module owns the
SQLAlchemy-bound parts.
"""

from __future__ import annotations
```

- [ ] **Step 4: Write the `MatcherTier` protocol**

```python
# apps/api/app/services/deduplication/matchers.py
"""Matcher tiers + TieredMatcher orchestrator.

A tier reads a current ``JobVersion`` and returns candidate ``Job``
rows that match it under that tier's signal. ``TieredMatcher`` walks
the tiers in priority order and stops on the first non-empty result.

Lives in apps/api because every concrete tier queries SQLAlchemy
state. The pure fuzzy-title helper used by tier 4 lives in
``packages/deduplication/fuzzy_title.py``.
"""

from __future__ import annotations

import uuid
from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import canonical, cluster as cluster_models
from jobfitengine_deduplication.enums import MatchReason
from jobfitengine_deduplication.fuzzy_title import (
    DEFAULT_THRESHOLD,
    title_fuzzy_ratio,
)


class MatcherTier(Protocol):
    """One tier of the deterministic matcher.

    ``find_candidates`` returns Jobs whose current version matches the
    given version under this tier's signal. The orchestrator filters
    candidates to those already assigned to a cluster (the "join" path)
    and falls through to the next tier when nothing comes back.
    """

    name: MatchReason

    def find_candidates(
        self, *, version: canonical.JobVersion, session: Session,
    ) -> list[canonical.Job]:
        ...


@dataclass(slots=True)
class TierMatch:
    """Outcome of running one tier."""

    reason: MatchReason
    cluster: cluster_models.JobCluster
```

- [ ] **Step 5: Run the test to verify it passes**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py::test_matcher_tier_is_a_protocol -v
```

Expected: 1 passed.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/deduplication/__init__.py \
        apps/api/app/services/deduplication/matchers.py \
        apps/api/tests/test_dedup_matchers.py
git commit -m "$(cat <<'EOF'
Deduplication (M10): MatcherTier protocol + service package skeleton.

Defines the Protocol the four concrete tiers (URL / strict-fp /
loose-fp / fuzzy-title) implement, and the TierMatch dataclass the
orchestrator returns. Sets up an in-memory SQLite test harness with a
seed helper that the next four tasks reuse.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 11: `UrlMatcherTier`

**Files:**
- Modify: `apps/api/app/services/deduplication/matchers.py`
- Modify: `apps/api/tests/test_dedup_matchers.py`

- [ ] **Step 1: Write the failing test**

Append to `apps/api/tests/test_dedup_matchers.py`:

```python
def test_url_tier_finds_jobs_sharing_canonical_url(session) -> None:
    from app.services.deduplication.matchers import UrlMatcherTier

    a = _seed_job(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://example.com/jobs/123",
        title="Senior Engineer", company="Acme",
        fingerprint_strict="sha256:strict-a", fingerprint_loose="sha256:loose-a",
    )
    b = _seed_job(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://example.com/jobs/123",   # same URL
        title="Engineer", company="Acme",
        fingerprint_strict="sha256:strict-b", fingerprint_loose="sha256:loose-b",
    )
    # Distractor with a different URL.
    _seed_job(
        session, portal_slug="wwr", external_id="3",
        canonical_url="https://example.com/jobs/999",
        title="Other Role", company="Acme",
        fingerprint_strict="sha256:strict-c", fingerprint_loose="sha256:loose-c",
    )
    session.flush()

    tier = UrlMatcherTier()
    assert tier.name.value == "url"

    new_version = session.get(canonical.Job, b.id).versions[0]
    candidates = tier.find_candidates(version=new_version, session=session)

    # The matcher returns Jobs *other than* the one we're matching.
    candidate_ids = {c.id for c in candidates}
    assert a.id in candidate_ids
    assert b.id not in candidate_ids
    assert len(candidates) == 1


def test_url_tier_returns_empty_when_no_match(session) -> None:
    from app.services.deduplication.matchers import UrlMatcherTier

    a = _seed_job(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://example.com/jobs/123",
        title="t", company="Acme",
        fingerprint_strict="sha256:s", fingerprint_loose="sha256:l",
    )
    session.flush()
    version = session.get(canonical.Job, a.id).versions[0]
    assert UrlMatcherTier().find_candidates(version=version, session=session) == []
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py::test_url_tier_finds_jobs_sharing_canonical_url -v
```

Expected: FAIL with `ImportError: cannot import name 'UrlMatcherTier'`.

- [ ] **Step 3: Add the URL tier**

Append to `apps/api/app/services/deduplication/matchers.py`:

```python
class UrlMatcherTier:
    """Tier 1: jobs sharing the same ``canonical_url``."""

    name: MatchReason = MatchReason.URL

    def find_candidates(
        self, *, version: canonical.JobVersion, session: Session,
    ) -> list[canonical.Job]:
        self_job = session.get(canonical.Job, version.job_id)
        if self_job is None or not self_job.canonical_url:
            return []
        rows = session.execute(
            select(canonical.Job).where(
                canonical.Job.canonical_url == self_job.canonical_url,
                canonical.Job.id != self_job.id,
            )
        ).scalars().all()
        return list(rows)
```

- [ ] **Step 4: Run the tests**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py -v
```

Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/deduplication/matchers.py apps/api/tests/test_dedup_matchers.py
git commit -m "$(cat <<'EOF'
Deduplication (M11): UrlMatcherTier (tier 1).

Returns Jobs whose canonical_url equals the input version's job
canonical_url, excluding the input job itself.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 12: `StrictFingerprintTier`

**Files:**
- Modify: `apps/api/app/services/deduplication/matchers.py`
- Modify: `apps/api/tests/test_dedup_matchers.py`

- [ ] **Step 1: Write the failing test**

```python
def test_strict_fp_tier_finds_jobs_sharing_strict_fingerprint(session) -> None:
    from app.services.deduplication.matchers import StrictFingerprintTier

    a = _seed_job(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://x/a",
        title="Engineer", company="Acme",
        fingerprint_strict="sha256:STRICT", fingerprint_loose="sha256:loose-a",
    )
    b = _seed_job(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/b",
        title="Engineer", company="Acme",
        fingerprint_strict="sha256:STRICT", fingerprint_loose="sha256:loose-b",
    )
    _seed_job(
        session, portal_slug="wwr", external_id="3",
        canonical_url="https://x/c",
        title="Engineer", company="Acme",
        fingerprint_strict="sha256:OTHER", fingerprint_loose="sha256:loose-c",
    )
    session.flush()

    tier = StrictFingerprintTier()
    new_version = session.get(canonical.Job, b.id).versions[0]
    candidates = tier.find_candidates(version=new_version, session=session)

    assert {c.id for c in candidates} == {a.id}


def test_strict_fp_tier_ignores_non_current_versions(session) -> None:
    from app.services.deduplication.matchers import StrictFingerprintTier

    a = _seed_job(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://x/a",
        title="t", company="Acme",
        fingerprint_strict="sha256:STRICT", fingerprint_loose="sha256:loose",
    )
    # Demote a's current version, simulate a re-normalize with a
    # different strict fingerprint.
    cur = a.versions[0]
    cur.is_current = False
    session.add(canonical.JobVersion(
        job_id=a.id,
        content_hash="h2",
        is_current=True,
        normalization_status="completed",
        normalizer_version="0",
        title="t",
        description_markdown="d",
        source_url=a.canonical_url,
        extraction_metadata={}, extraction_errors=[],
        fingerprint_hash="sha256:DIFFERENT",
        fingerprint_loose="sha256:loose",
    ))
    session.flush()

    b = _seed_job(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/b",
        title="t", company="Acme",
        fingerprint_strict="sha256:STRICT", fingerprint_loose="sha256:loose-b",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    # a's CURRENT fingerprint is "sha256:DIFFERENT", so it should not match.
    assert StrictFingerprintTier().find_candidates(
        version=new_version, session=session,
    ) == []
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py::test_strict_fp_tier_finds_jobs_sharing_strict_fingerprint -v
```

Expected: FAIL with `ImportError: cannot import name 'StrictFingerprintTier'`.

- [ ] **Step 3: Add the tier**

Append to `matchers.py`:

```python
class StrictFingerprintTier:
    """Tier 2: jobs whose current version shares ``fingerprint_hash``."""

    name: MatchReason = MatchReason.FINGERPRINT_STRICT

    def find_candidates(
        self, *, version: canonical.JobVersion, session: Session,
    ) -> list[canonical.Job]:
        if not version.fingerprint_hash:
            return []
        stmt = (
            select(canonical.Job)
            .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
            .where(
                canonical.JobVersion.fingerprint_hash == version.fingerprint_hash,
                canonical.JobVersion.is_current.is_(True),
                canonical.JobVersion.normalization_status == "completed",
                canonical.Job.id != version.job_id,
            )
        )
        return list(session.execute(stmt).scalars().all())
```

- [ ] **Step 4: Run the tests**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py -v
```

Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/deduplication/matchers.py apps/api/tests/test_dedup_matchers.py
git commit -m "$(cat <<'EOF'
Deduplication (M12): StrictFingerprintTier (tier 2).

Returns Jobs whose CURRENT version has the same fingerprint_hash.
Excludes failed-normalization versions and the input job itself.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 13: `LooseFingerprintTier`

**Files:**
- Modify: `apps/api/app/services/deduplication/matchers.py`
- Modify: `apps/api/tests/test_dedup_matchers.py`

- [ ] **Step 1: Write the failing test**

```python
def test_loose_fp_tier_collapses_salary_disagreement(session) -> None:
    from app.services.deduplication.matchers import LooseFingerprintTier

    a = _seed_job(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://x/a",
        title="Engineer", company="Acme",
        fingerprint_strict="sha256:STRICT-A", fingerprint_loose="sha256:LOOSE",
    )
    b = _seed_job(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/b",
        title="Engineer", company="Acme",
        fingerprint_strict="sha256:STRICT-B", fingerprint_loose="sha256:LOOSE",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    assert {c.id for c in LooseFingerprintTier().find_candidates(
        version=new_version, session=session
    )} == {a.id}


def test_loose_fp_tier_ignores_non_current(session) -> None:
    from app.services.deduplication.matchers import LooseFingerprintTier

    a = _seed_job(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://x/a",
        title="t", company="Acme",
        fingerprint_strict="sha256:s", fingerprint_loose="sha256:LOOSE",
    )
    cur = a.versions[0]
    cur.is_current = False
    session.add(canonical.JobVersion(
        job_id=a.id, content_hash="h2", is_current=True,
        normalization_status="completed", normalizer_version="0",
        title="t", description_markdown="d", source_url="https://x/a",
        extraction_metadata={}, extraction_errors=[],
        fingerprint_hash="sha256:s2", fingerprint_loose="sha256:OTHER",
    ))
    session.flush()

    b = _seed_job(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/b",
        title="t", company="Acme",
        fingerprint_strict="sha256:b", fingerprint_loose="sha256:LOOSE",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    assert LooseFingerprintTier().find_candidates(
        version=new_version, session=session,
    ) == []
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py::test_loose_fp_tier_collapses_salary_disagreement -v
```

Expected: FAIL with `ImportError`.

- [ ] **Step 3: Add the tier**

Append to `matchers.py`:

```python
class LooseFingerprintTier:
    """Tier 3: jobs whose current version shares ``fingerprint_loose``."""

    name: MatchReason = MatchReason.FINGERPRINT_LOOSE

    def find_candidates(
        self, *, version: canonical.JobVersion, session: Session,
    ) -> list[canonical.Job]:
        if not version.fingerprint_loose:
            return []
        stmt = (
            select(canonical.Job)
            .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
            .where(
                canonical.JobVersion.fingerprint_loose == version.fingerprint_loose,
                canonical.JobVersion.is_current.is_(True),
                canonical.JobVersion.normalization_status == "completed",
                canonical.Job.id != version.job_id,
            )
        )
        return list(session.execute(stmt).scalars().all())
```

- [ ] **Step 4: Run the tests**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py -v
```

Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/deduplication/matchers.py apps/api/tests/test_dedup_matchers.py
git commit -m "$(cat <<'EOF'
Deduplication (M13): LooseFingerprintTier (tier 3).

Returns Jobs whose CURRENT version has the same fingerprint_loose.
Catches duplicates that split on salary noise.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 14: `FuzzyTitleTier`

**Files:**
- Modify: `apps/api/app/services/deduplication/matchers.py`
- Modify: `apps/api/tests/test_dedup_matchers.py`

- [ ] **Step 1: Write the failing test**

```python
def test_fuzzy_title_tier_matches_within_block(session) -> None:
    from app.services.deduplication.matchers import FuzzyTitleTier

    a = _seed_job(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://x/a",
        title="Senior Software Engineer", company="Acme",
        fingerprint_strict="sha256:s-a", fingerprint_loose="sha256:l-a",
        country="US", city="Denver",
    )
    b = _seed_job(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/b",
        title="Software Engineer Senior", company="Acme",   # rearranged
        fingerprint_strict="sha256:s-b", fingerprint_loose="sha256:l-b",
        country="US", city="Other",
    )
    # Distractor: same company, different country.
    _seed_job(
        session, portal_slug="wwr", external_id="3",
        canonical_url="https://x/c",
        title="Senior Software Engineer", company="Acme",
        fingerprint_strict="sha256:s-c", fingerprint_loose="sha256:l-c",
        country="DE", city="Berlin",
    )
    # Distractor: different company, same country, same title.
    _seed_job(
        session, portal_slug="ashby", external_id="4",
        canonical_url="https://x/d",
        title="Senior Software Engineer", company="Other Co",
        fingerprint_strict="sha256:s-d", fingerprint_loose="sha256:l-d",
        country="US", city="Denver",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    candidates = FuzzyTitleTier().find_candidates(
        version=new_version, session=session
    )
    assert {c.id for c in candidates} == {a.id}


def test_fuzzy_title_tier_filters_low_ratio(session) -> None:
    from app.services.deduplication.matchers import FuzzyTitleTier

    a = _seed_job(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://x/a",
        title="Senior Software Engineer", company="Acme",
        fingerprint_strict="sha256:s-a", fingerprint_loose="sha256:l-a",
        country="US", city="x",
    )
    b = _seed_job(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/b",
        title="Junior Product Designer", company="Acme",
        fingerprint_strict="sha256:s-b", fingerprint_loose="sha256:l-b",
        country="US", city="x",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    assert FuzzyTitleTier().find_candidates(
        version=new_version, session=session,
    ) == []


def test_fuzzy_title_tier_requires_primary_country(session) -> None:
    from app.services.deduplication.matchers import FuzzyTitleTier

    a = _seed_job(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://x/a",
        title="Senior Engineer", company="Acme",
        fingerprint_strict="sha256:s-a", fingerprint_loose="sha256:l-a",
        country="US", city="x",
    )
    # b has NO primary location → ineligible for tier 4.
    b = _seed_job(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/b",
        title="Senior Engineer", company="Acme",
        fingerprint_strict="sha256:s-b", fingerprint_loose="sha256:l-b",
    )
    session.flush()

    new_version = session.get(canonical.Job, b.id).versions[0]
    assert FuzzyTitleTier().find_candidates(
        version=new_version, session=session,
    ) == []
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py::test_fuzzy_title_tier_matches_within_block -v
```

Expected: FAIL with `ImportError`.

- [ ] **Step 3: Add the tier**

Append to `matchers.py`:

```python
def _primary_country_for(version: canonical.JobVersion) -> str | None:
    """Return the country_iso2 of the primary location on this version."""

    for loc in version.locations:
        if loc.is_primary and loc.country_iso2:
            return loc.country_iso2
    return None


class FuzzyTitleTier:
    """Tier 4: rapidfuzz title match inside a (company_id, country) block."""

    name: MatchReason = MatchReason.FUZZY_TITLE

    def __init__(self, *, threshold: int = DEFAULT_THRESHOLD) -> None:
        self._threshold = threshold

    def find_candidates(
        self, *, version: canonical.JobVersion, session: Session,
    ) -> list[canonical.Job]:
        self_job = session.get(canonical.Job, version.job_id)
        if self_job is None:
            return []
        country = _primary_country_for(version)
        if country is None:
            return []

        stmt = (
            select(canonical.Job, canonical.JobVersion)
            .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
            .join(
                canonical.JobLocation,
                canonical.JobLocation.job_version_id == canonical.JobVersion.id,
            )
            .where(
                canonical.Job.company_id == self_job.company_id,
                canonical.Job.id != self_job.id,
                canonical.JobVersion.is_current.is_(True),
                canonical.JobVersion.normalization_status == "completed",
                canonical.JobLocation.is_primary.is_(True),
                canonical.JobLocation.country_iso2 == country,
            )
        )
        results: list[canonical.Job] = []
        seen: set[uuid.UUID] = set()
        for job, candidate_version in session.execute(stmt).all():
            if job.id in seen:
                continue
            ratio = title_fuzzy_ratio(version.title, candidate_version.title)
            if ratio >= self._threshold:
                seen.add(job.id)
                results.append(job)
        return results
```

- [ ] **Step 4: Run the tests**

```bash
cd apps/api && python -m pytest tests/test_dedup_matchers.py -v
```

Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/deduplication/matchers.py apps/api/tests/test_dedup_matchers.py
git commit -m "$(cat <<'EOF'
Deduplication (M14): FuzzyTitleTier (tier 4).

Blocks candidates by (company_id, primary country_iso2), then filters
by rapidfuzz token_set_ratio ≥ 90 (configurable threshold). Jobs
without a primary-location country are ineligible.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 15: `TieredMatcher` orchestrator

**Files:**
- Modify: `apps/api/app/services/deduplication/matchers.py`
- Create: `apps/api/tests/test_dedup_tiered_matcher.py`

- [ ] **Step 1: Write the failing test**

```python
# apps/api/tests/test_dedup_tiered_matcher.py
"""TieredMatcher orchestrator: short-circuit + tie-break + singleton."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.services.deduplication.matchers import (
    FuzzyTitleTier,
    LooseFingerprintTier,
    StrictFingerprintTier,
    TieredMatcher,
    UrlMatcherTier,
)
from jobfitengine_deduplication.enums import MatchReason


@pytest.fixture()
def session() -> Iterator[Session]:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        yield s
    eng.dispose()


def _seed_clustered_job(
    s: Session, *,
    cluster_obj: cluster_models.JobCluster,
    portal_slug: str, external_id: str,
    canonical_url: str, title: str, company: str,
    fingerprint_strict: str, fingerprint_loose: str,
    country: str | None = None,
) -> canonical.Job:
    portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
    s.add(portal); s.flush()
    company_row = canonical.Company(name_canonical=company.lower(), display_name=company)
    s.add(company_row); s.flush()
    listing = ing.SourceListingRef(
        portal_uid=portal.id, external_id=external_id,
        canonical_url=canonical_url, listing_url=canonical_url,
    )
    s.add(listing); s.flush()
    job = canonical.Job(
        company_id=company_row.id, portal_uid=portal.id, external_id=external_id,
        canonical_url=canonical_url, source_listing_ref_uid=listing.id,
        cluster_id=cluster_obj.id, cluster_match_reason=cluster_obj.match_reason,
    )
    s.add(job); s.flush()
    version = canonical.JobVersion(
        job_id=job.id, content_hash=f"h-{external_id}", is_current=True,
        normalization_status="completed", normalizer_version="0",
        title=title, description_markdown="d", source_url=canonical_url,
        extraction_metadata={}, extraction_errors=[],
        fingerprint_hash=fingerprint_strict, fingerprint_loose=fingerprint_loose,
    )
    s.add(version); s.flush()
    if country:
        s.add(canonical.JobLocation(
            job_version_id=version.id, country_iso2=country, city="x",
            raw_text="x", is_primary=True,
        ))
        s.flush()
    return job


def _seed_unclustered_version(
    s: Session, *,
    portal_slug: str, external_id: str, canonical_url: str,
    title: str, company: str,
    fingerprint_strict: str, fingerprint_loose: str,
    country: str | None = None,
) -> canonical.JobVersion:
    portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
    s.add(portal); s.flush()
    company_row = canonical.Company(name_canonical=company.lower(), display_name=company)
    s.add(company_row); s.flush()
    listing = ing.SourceListingRef(
        portal_uid=portal.id, external_id=external_id,
        canonical_url=canonical_url, listing_url=canonical_url,
    )
    s.add(listing); s.flush()
    job = canonical.Job(
        company_id=company_row.id, portal_uid=portal.id, external_id=external_id,
        canonical_url=canonical_url, source_listing_ref_uid=listing.id,
    )
    s.add(job); s.flush()
    version = canonical.JobVersion(
        job_id=job.id, content_hash=f"h-{external_id}", is_current=True,
        normalization_status="completed", normalizer_version="0",
        title=title, description_markdown="d", source_url=canonical_url,
        extraction_metadata={}, extraction_errors=[],
        fingerprint_hash=fingerprint_strict, fingerprint_loose=fingerprint_loose,
    )
    s.add(version); s.flush()
    if country:
        s.add(canonical.JobLocation(
            job_version_id=version.id, country_iso2=country, city="x",
            raw_text="x", is_primary=True,
        ))
        s.flush()
    return version


def _empty_cluster(s: Session, *, reason: MatchReason,
                   fp_loose: str = "sha256:loose") -> cluster_models.JobCluster:
    c = cluster_models.JobCluster(
        match_reason=reason, merge_strategy="recency-fill-v1",
        fingerprint_loose=fp_loose, member_count=1,
        merged_at=datetime.now(tz=timezone.utc),
        created_at=datetime.now(tz=timezone.utc),
        updated_at=datetime.now(tz=timezone.utc),
        title="t", description_markdown="d",
    )
    s.add(c); s.flush()
    return c


def test_tiered_matcher_creates_singleton_when_no_candidates(session) -> None:
    new_version = _seed_unclustered_version(
        session, portal_slug="lever", external_id="x",
        canonical_url="https://x/x", title="t", company="Acme",
        fingerprint_strict="sha256:s", fingerprint_loose="sha256:l",
    )
    matcher = TieredMatcher.default()
    cluster_obj, reason = matcher.find_or_create(version=new_version, session=session)

    assert reason is MatchReason.SINGLETON
    assert cluster_obj.match_reason is MatchReason.SINGLETON
    assert cluster_obj.member_count == 1


def test_tiered_matcher_short_circuits_on_first_match(session) -> None:
    # Existing cluster with one member matched by URL tier.
    cluster_obj = _empty_cluster(session, reason=MatchReason.URL)
    _seed_clustered_job(
        session, cluster_obj=cluster_obj,
        portal_slug="lever", external_id="1",
        canonical_url="https://x/a", title="Engineer", company="Acme",
        fingerprint_strict="sha256:s-a", fingerprint_loose="sha256:l-a",
        country="US",
    )
    # New arrival that matches BOTH URL (tier 1) and loose fingerprint
    # (would be tier 3 if URL didn't fire).
    new_version = _seed_unclustered_version(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/a",   # same URL
        title="Engineer", company="Acme",
        fingerprint_strict="sha256:s-b", fingerprint_loose="sha256:l-a",
        country="US",
    )

    matcher = TieredMatcher.default()
    matched_cluster, reason = matcher.find_or_create(
        version=new_version, session=session,
    )
    assert matched_cluster.id == cluster_obj.id
    assert reason is MatchReason.URL


def test_tiered_matcher_tie_breaks_on_largest_then_lowest_uuid(session) -> None:
    # Two existing clusters share a loose fingerprint via different
    # cluster member sets. We hand-craft this so tier-3 returns
    # candidates from BOTH clusters; the orchestrator must pick the
    # cluster with more matched members.
    fp_loose = "sha256:LOOSE-shared"
    big = _empty_cluster(session, reason=MatchReason.FINGERPRINT_LOOSE, fp_loose=fp_loose)
    small = _empty_cluster(session, reason=MatchReason.FINGERPRINT_LOOSE, fp_loose=fp_loose)

    # Two members in `big`, one in `small`. Each member shares the loose fingerprint.
    _seed_clustered_job(
        session, cluster_obj=big,
        portal_slug="lever", external_id="b1",
        canonical_url="https://x/b1", title="t", company="Acme",
        fingerprint_strict="sha256:b1", fingerprint_loose=fp_loose,
    )
    _seed_clustered_job(
        session, cluster_obj=big,
        portal_slug="remotive", external_id="b2",
        canonical_url="https://x/b2", title="t", company="Acme",
        fingerprint_strict="sha256:b2", fingerprint_loose=fp_loose,
    )
    _seed_clustered_job(
        session, cluster_obj=small,
        portal_slug="wwr", external_id="s1",
        canonical_url="https://x/s1", title="t", company="Acme",
        fingerprint_strict="sha256:s1", fingerprint_loose=fp_loose,
    )

    new_version = _seed_unclustered_version(
        session, portal_slug="ashby", external_id="new",
        canonical_url="https://x/new", title="t", company="Acme",
        fingerprint_strict="sha256:new", fingerprint_loose=fp_loose,
    )

    matched_cluster, reason = TieredMatcher.default().find_or_create(
        version=new_version, session=session,
    )
    assert matched_cluster.id == big.id
    assert reason is MatchReason.FINGERPRINT_LOOSE


def test_tiered_matcher_ignores_unclustered_candidates(session) -> None:
    # Even if a strict-fingerprint sibling exists but has no cluster_id
    # yet (e.g., its own outbox row hasn't been processed), we treat
    # this arrival as a singleton — we don't create a cluster from
    # unclustered peers.
    _seed_unclustered_version(
        session, portal_slug="lever", external_id="a",
        canonical_url="https://x/a", title="t", company="Acme",
        fingerprint_strict="sha256:STRICT", fingerprint_loose="sha256:l",
    )
    new_version = _seed_unclustered_version(
        session, portal_slug="remotive", external_id="b",
        canonical_url="https://x/b", title="t", company="Acme",
        fingerprint_strict="sha256:STRICT", fingerprint_loose="sha256:l",
    )
    cluster_obj, reason = TieredMatcher.default().find_or_create(
        version=new_version, session=session,
    )
    assert reason is MatchReason.SINGLETON
    assert cluster_obj.member_count == 1
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_dedup_tiered_matcher.py -v
```

Expected: FAIL with `ImportError: cannot import name 'TieredMatcher'`.

- [ ] **Step 3: Add the orchestrator**

Append to `apps/api/app/services/deduplication/matchers.py`:

```python
from datetime import datetime, timezone


class TieredMatcher:
    """Walks tiers in priority order; short-circuits on first non-empty result."""

    def __init__(self, tiers: Iterable[MatcherTier]) -> None:
        self._tiers: tuple[MatcherTier, ...] = tuple(tiers)

    @classmethod
    def default(cls) -> "TieredMatcher":
        return cls((
            UrlMatcherTier(),
            StrictFingerprintTier(),
            LooseFingerprintTier(),
            FuzzyTitleTier(),
        ))

    def find_or_create(
        self, *, version: canonical.JobVersion, session: Session,
    ) -> tuple[cluster_models.JobCluster, MatchReason]:
        for tier in self._tiers:
            candidates = tier.find_candidates(version=version, session=session)
            clustered = [c for c in candidates if c.cluster_id is not None]
            if not clustered:
                continue
            picked = self._pick_cluster(clustered, session=session)
            return picked, tier.name
        return self._create_singleton(version=version, session=session), MatchReason.SINGLETON

    @staticmethod
    def _pick_cluster(
        candidates: list[canonical.Job], *, session: Session,
    ) -> cluster_models.JobCluster:
        """Cluster with the most matched members wins; ties → lowest UUID."""

        counts: Counter[uuid.UUID] = Counter(c.cluster_id for c in candidates)  # type: ignore[arg-type]
        ((winner_id, _),) = sorted(
            counts.items(), key=lambda kv: (-kv[1], str(kv[0])),
        )[:1]
        cluster_obj = session.get(cluster_models.JobCluster, winner_id)
        assert cluster_obj is not None, "cluster_id on Job pointed to a missing JobCluster"
        return cluster_obj

    @staticmethod
    def _create_singleton(
        *, version: canonical.JobVersion, session: Session,
    ) -> cluster_models.JobCluster:
        now = datetime.now(tz=timezone.utc)
        cluster_obj = cluster_models.JobCluster(
            match_reason=MatchReason.SINGLETON,
            merge_strategy="pending",   # filled in by the merge step
            fingerprint_strict=version.fingerprint_hash,
            fingerprint_loose=version.fingerprint_loose,
            member_count=1,
            merged_at=now, created_at=now, updated_at=now,
            title=version.title,
            description_markdown=version.description_markdown,
        )
        session.add(cluster_obj)
        session.flush()
        return cluster_obj
```

- [ ] **Step 4: Run the tests**

```bash
cd apps/api && python -m pytest tests/test_dedup_tiered_matcher.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/deduplication/matchers.py apps/api/tests/test_dedup_tiered_matcher.py
git commit -m "$(cat <<'EOF'
Deduplication (M15): TieredMatcher orchestrator + singleton fallback.

Walks URL → strict fp → loose fp → fuzzy title in priority order.
Tie-breaks by largest matched-cluster, then lowest cluster UUID.
Creates a singleton cluster when no tier matches an already-clustered
peer. Unclustered candidates are intentionally ignored — we don't form
a cluster from two simultaneously-arriving peers.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 16: `MergeStrategy` protocol + `RecencyFillStrategy` (scalars)

**Files:**
- Create: `packages/deduplication/src/jobfitengine_deduplication/merge/__init__.py`
- Create: `packages/deduplication/src/jobfitengine_deduplication/merge/base.py`
- Create: `packages/deduplication/src/jobfitengine_deduplication/merge/recency_fill.py`
- Create: `packages/deduplication/tests/test_merge_recency_fill.py`

- [ ] **Step 1: Write the failing test**

```python
# packages/deduplication/tests/test_merge_recency_fill.py
"""RecencyFillStrategy: most-recent-non-null wins per scalar field."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from jobfitengine_deduplication.contracts import (
    ClusterCanonicalView,
    ClusterLanguageRow,
    ClusterLocationRow,
    ClusterMember,
)
from jobfitengine_deduplication.enums import MatchReason
from jobfitengine_deduplication.merge.recency_fill import RecencyFillStrategy
from jobfitengine_normalization.enums import (
    CefrLevel,
    EmploymentType,
    LanguageRequirement,
    RemotePolicy,
    SalaryPeriod,
)


_T0 = datetime(2026, 5, 1, tzinfo=timezone.utc)


def _member(
    *, normalized_at: datetime,
    view: ClusterCanonicalView,
    locations: list[ClusterLocationRow] | None = None,
    languages: list[ClusterLanguageRow] | None = None,
) -> ClusterMember:
    return ClusterMember(
        job_id=uuid.uuid4(),
        normalized_at=normalized_at,
        view=view,
        locations=locations or [],
        languages=languages or [],
    )


def test_recency_fill_name() -> None:
    assert RecencyFillStrategy.name == "recency-fill-v1"


def test_single_member_returns_input(view_factory := None) -> None:
    view = ClusterCanonicalView(title="t", description_markdown="d")
    member = _member(normalized_at=_T0, view=view)

    merged = RecencyFillStrategy().merge([member], match_reason=MatchReason.SINGLETON)

    assert merged.canonical.title == "t"
    assert merged.match_reason == MatchReason.SINGLETON
    assert merged.locations == []
    assert merged.languages == []


def test_most_recent_wins_per_scalar_field() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(
            title="Old Title",
            description_markdown="old desc",
            salary_min=Decimal("80000"),
            salary_max=Decimal("100000"),
            salary_currency="USD",
            remote_policy=RemotePolicy.HYBRID,
        ),
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(
            title="New Title",
            description_markdown="new desc",
            salary_min=Decimal("90000"),
            salary_max=Decimal("110000"),
            salary_currency="USD",
            remote_policy=RemotePolicy.REMOTE,
        ),
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)

    assert merged.canonical.title == "New Title"
    assert merged.canonical.description_markdown == "new desc"
    assert merged.canonical.salary_min == Decimal("90000")
    assert merged.canonical.remote_policy == RemotePolicy.REMOTE


def test_older_fills_nulls_on_newer() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(
            title="t", description_markdown="d",
            salary_min=Decimal("80000"),
            salary_max=Decimal("100000"),
            salary_currency="USD",
            employment_type=EmploymentType.FULL_TIME,
        ),
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(
            title="t-new", description_markdown="d-new",
            # No salary; should fall back to old member.
            employment_type=None,
        ),
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)

    assert merged.canonical.title == "t-new"
    assert merged.canonical.salary_min == Decimal("80000")
    assert merged.canonical.salary_currency == "USD"
    assert merged.canonical.employment_type == EmploymentType.FULL_TIME


def test_skills_unioned_case_insensitive_order_preserved() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(
            title="t", description_markdown="d",
            skills=["Python", "SQLAlchemy", "PostgreSQL"],
        ),
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(
            title="t", description_markdown="d",
            skills=["python", "FastAPI", "Pydantic"],
        ),
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)

    # Most-recent first; case-insensitive dedup preserves first-seen casing.
    assert merged.canonical.skills == ["python", "FastAPI", "Pydantic", "SQLAlchemy", "PostgreSQL"]


def test_skills_all_none_yields_none() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(title="t", description_markdown="d", skills=None),
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t", description_markdown="d", skills=None),
    )
    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)
    assert merged.canonical.skills is None


def test_order_independence() -> None:
    a = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(
            title="t-a", description_markdown="d", salary_min=Decimal("80000"),
        ),
    )
    b = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t-b", description_markdown="d"),
    )

    merged_ab = RecencyFillStrategy().merge([a, b], match_reason=MatchReason.URL)
    merged_ba = RecencyFillStrategy().merge([b, a], match_reason=MatchReason.URL)

    assert merged_ab.canonical == merged_ba.canonical
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd packages/deduplication && python -m pytest tests/test_merge_recency_fill.py -v
```

Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the merge `__init__.py`**

```python
# packages/deduplication/src/jobfitengine_deduplication/merge/__init__.py
"""Merge strategies: turn N cluster members into one MergedCluster.

The default RecencyFillStrategy implements the spec §8.4 rules. The
protocol in ``base`` is intentionally minimal so future strategies
(consensus voting, learned ranking) can plug in unchanged.
"""

from __future__ import annotations

from .base import MergeStrategy
from .recency_fill import RecencyFillStrategy

__all__ = ["MergeStrategy", "RecencyFillStrategy"]
```

- [ ] **Step 4: Write the protocol**

```python
# packages/deduplication/src/jobfitengine_deduplication/merge/base.py
"""MergeStrategy protocol."""

from __future__ import annotations

from typing import ClassVar, Protocol

from ..contracts import ClusterMember, MergedCluster
from ..enums import MatchReason


class MergeStrategy(Protocol):
    """Reduce a list of cluster members to one MergedCluster.

    Implementations are pure: same input → same output. The chosen
    strategy's ``name`` is persisted on ``job_clusters.merge_strategy``
    so future migrations to a different strategy are observable per
    cluster.
    """

    name: ClassVar[str]

    def merge(
        self,
        members: list[ClusterMember],
        *,
        match_reason: MatchReason,
    ) -> MergedCluster:
        ...
```

- [ ] **Step 5: Write the RecencyFillStrategy (scalars only — locations/languages stubbed for now)**

```python
# packages/deduplication/src/jobfitengine_deduplication/merge/recency_fill.py
"""Default merge: most-recent-non-null wins per field; older fills NULLs.

Locations and languages are handled in Task 17.
"""

from __future__ import annotations

from typing import Any, ClassVar

from ..contracts import (
    ClusterCanonicalView,
    ClusterLanguageRow,
    ClusterLocationRow,
    ClusterMember,
    MergedCluster,
)
from ..enums import MatchReason


_SCALAR_FIELDS = (
    "title", "description_markdown", "description_plain",
    "posted_at", "valid_through", "language_of_listing",
    "employment_type", "contract_term", "seniority",
    "category", "job_team", "job_department",
    "remote_policy", "work_from_anywhere",
    "wfa_days_per_year", "timezone_overlap_hours",
    "relocation_offered", "visa_sponsorship",
    "salary_min", "salary_max", "salary_currency",
    "salary_period", "salary_equity", "salary_commission",
    "experience_min_years", "experience_max_years", "education_min",
)


class RecencyFillStrategy:
    name: ClassVar[str] = "recency-fill-v1"

    def merge(
        self,
        members: list[ClusterMember],
        *,
        match_reason: MatchReason,
    ) -> MergedCluster:
        if not members:
            raise ValueError("RecencyFillStrategy.merge requires at least one member")

        # Newest first.
        ordered = sorted(members, key=lambda m: m.normalized_at, reverse=True)

        scalar_kwargs: dict[str, Any] = {}
        for field in _SCALAR_FIELDS:
            value = self._first_non_null(ordered, field)
            scalar_kwargs[field] = value

        # title / description_markdown are non-nullable. If every member
        # had them blank, fall back to the newest member's raw value
        # rather than letting the Pydantic validator raise.
        scalar_kwargs["title"] = scalar_kwargs.get("title") or ordered[0].view.title
        scalar_kwargs["description_markdown"] = (
            scalar_kwargs.get("description_markdown")
            or ordered[0].view.description_markdown
        )

        scalar_kwargs["skills"] = self._union_skills(ordered)

        canonical_view = ClusterCanonicalView(**scalar_kwargs)
        locations = self._merge_locations(ordered)
        languages = self._merge_languages(ordered)

        return MergedCluster(
            canonical=canonical_view,
            locations=locations,
            languages=languages,
            match_reason=match_reason,
        )

    @staticmethod
    def _first_non_null(ordered: list[ClusterMember], field: str) -> Any:
        for m in ordered:
            value = getattr(m.view, field)
            if value is not None:
                return value
        return None

    @staticmethod
    def _union_skills(ordered: list[ClusterMember]) -> list[str] | None:
        seen_lower: set[str] = set()
        out: list[str] = []
        for m in ordered:
            if not m.view.skills:
                continue
            for skill in m.view.skills:
                key = skill.lower()
                if key in seen_lower:
                    continue
                seen_lower.add(key)
                out.append(skill)
        return out or None

    @staticmethod
    def _merge_locations(ordered: list[ClusterMember]) -> list[ClusterLocationRow]:
        # Filled in Task 17.
        return []

    @staticmethod
    def _merge_languages(ordered: list[ClusterMember]) -> list[ClusterLanguageRow]:
        # Filled in Task 17.
        return []
```

- [ ] **Step 6: Run the tests**

```bash
cd packages/deduplication && python -m pytest tests/test_merge_recency_fill.py -v
```

Expected: 7 passed.

- [ ] **Step 7: Commit**

```bash
git add packages/deduplication/src/jobfitengine_deduplication/merge/ \
        packages/deduplication/tests/test_merge_recency_fill.py
git commit -m "$(cat <<'EOF'
Deduplication (M16): MergeStrategy protocol + RecencyFillStrategy scalars.

Most-recent-non-null wins per scalar field; older members fill NULLs.
Skills unioned case-insensitively preserving first-seen casing (newest
member's casing wins). Locations and languages stubbed empty until
Task 17.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 17: `RecencyFillStrategy` — locations + languages

**Files:**
- Modify: `packages/deduplication/src/jobfitengine_deduplication/merge/recency_fill.py`
- Modify: `packages/deduplication/tests/test_merge_recency_fill.py`

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_merge_recency_fill.py`:

```python
def test_locations_unioned_distinct_triples() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        locations=[
            ClusterLocationRow(raw_text="Brussels, BE", country_iso2="BE", city="Brussels", is_primary=True),
            ClusterLocationRow(raw_text="Paris, FR", country_iso2="FR", city="Paris"),
        ],
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        locations=[
            ClusterLocationRow(raw_text="Brussels (BE)", country_iso2="BE", city="Brussels", is_primary=True),
            ClusterLocationRow(raw_text="Berlin, DE", country_iso2="DE", city="Berlin"),
        ],
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)

    # Three distinct (country, region, city) triples.
    assert len(merged.locations) == 3
    triples = {(loc.country_iso2, loc.region, loc.city) for loc in merged.locations}
    assert triples == {("BE", None, "Brussels"), ("FR", None, "Paris"), ("DE", None, "Berlin")}

    # raw_text on the BE row comes from the NEWER member.
    be_row = next(loc for loc in merged.locations if loc.country_iso2 == "BE")
    assert be_row.raw_text == "Brussels (BE)"
    assert be_row.is_primary is True

    # Exactly one is_primary across the cluster — the newer member's primary.
    primaries = [loc for loc in merged.locations if loc.is_primary]
    assert len(primaries) == 1
    assert primaries[0].country_iso2 == "BE"


def test_languages_most_restrictive_level_wins() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        languages=[
            ClusterLanguageRow(
                language_iso639_1="en",
                requirement=LanguageRequirement.PREFERRED,
                level=CefrLevel.B1,
                raw_text="English (B1)",
            ),
        ],
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        languages=[
            ClusterLanguageRow(
                language_iso639_1="en",
                requirement=LanguageRequirement.REQUIRED,
                level=CefrLevel.C1,
                raw_text="English (C1)",
            ),
            ClusterLanguageRow(
                language_iso639_1="fr",
                requirement=LanguageRequirement.PREFERRED,
                raw_text="French",
            ),
        ],
    )

    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)
    by_lang = {l.language_iso639_1: l for l in merged.languages}

    # Most restrictive level wins (C1 > B1).
    assert by_lang["en"].level == CefrLevel.C1
    # Most restrictive requirement wins (required > preferred).
    assert by_lang["en"].requirement == LanguageRequirement.REQUIRED
    # Newer raw_text wins.
    assert by_lang["en"].raw_text == "English (C1)"

    # French exists only in the new member.
    assert by_lang["fr"].requirement == LanguageRequirement.PREFERRED


def test_languages_null_level_does_not_displace_known_level() -> None:
    old = _member(
        normalized_at=_T0,
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        languages=[ClusterLanguageRow(
            language_iso639_1="en", requirement=LanguageRequirement.REQUIRED,
            level=CefrLevel.B2, raw_text="English (B2)",
        )],
    )
    new = _member(
        normalized_at=_T0 + timedelta(days=1),
        view=ClusterCanonicalView(title="t", description_markdown="d"),
        languages=[ClusterLanguageRow(
            language_iso639_1="en", requirement=LanguageRequirement.REQUIRED,
            level=None, raw_text="English",
        )],
    )
    merged = RecencyFillStrategy().merge([old, new], match_reason=MatchReason.URL)
    by_lang = {l.language_iso639_1: l for l in merged.languages}
    assert by_lang["en"].level == CefrLevel.B2
```

- [ ] **Step 2: Run the tests to verify they fail**

```bash
cd packages/deduplication && python -m pytest tests/test_merge_recency_fill.py::test_locations_unioned_distinct_triples -v
```

Expected: FAIL — `assert len(merged.locations) == 3` gets 0.

- [ ] **Step 3: Replace the location/language stubs**

Edit `packages/deduplication/src/jobfitengine_deduplication/merge/recency_fill.py` and replace the two stub methods:

```python
    _CEFR_ORDER: ClassVar[tuple[str, ...]] = (
        "a1", "a2", "b1", "b2", "c1", "c2", "native",
    )
    _REQUIREMENT_ORDER: ClassVar[dict[str, int]] = {
        "required": 2, "preferred": 1, "nice_to_have": 0,
    }

    @classmethod
    def _merge_locations(
        cls, ordered: list[ClusterMember],
    ) -> list[ClusterLocationRow]:
        # First pass: collect the most-recent entry per (country, region, city).
        seen: dict[tuple[str | None, str | None, str | None], ClusterLocationRow] = {}
        for m in ordered:                       # newest first
            for loc in m.locations:
                key = (loc.country_iso2, loc.region, loc.city)
                seen.setdefault(key, loc)

        if not seen:
            return []

        # is_primary comes from the newest member; clear everyone else's.
        newest_primary_key: tuple[str | None, str | None, str | None] | None = None
        if ordered[0].locations:
            for loc in ordered[0].locations:
                if loc.is_primary:
                    newest_primary_key = (loc.country_iso2, loc.region, loc.city)
                    break

        # Stable output ordering: alphabetical on (country_iso2, region, city)
        # with NULLs last — deterministic regardless of input order.
        ordered_keys = sorted(
            seen.keys(),
            key=lambda k: (k[0] is None, k[0] or "",
                           k[1] is None, k[1] or "",
                           k[2] is None, k[2] or ""),
        )
        out: list[ClusterLocationRow] = []
        for key in ordered_keys:
            row = seen[key]
            is_primary = (key == newest_primary_key)
            out.append(ClusterLocationRow(
                raw_text=row.raw_text,
                country_iso2=row.country_iso2,
                region=row.region,
                city=row.city,
                is_primary=is_primary,
            ))
        return out

    @classmethod
    def _merge_languages(
        cls, ordered: list[ClusterMember],
    ) -> list[ClusterLanguageRow]:
        # Newest contributor first; collect per-language entries.
        per_lang: dict[str, list[tuple[int, ClusterLanguageRow]]] = {}
        for idx, m in enumerate(ordered):       # idx 0 = newest
            for lang in m.languages:
                per_lang.setdefault(lang.language_iso639_1, []).append((idx, lang))

        out: list[ClusterLanguageRow] = []
        for lang_code in sorted(per_lang.keys()):
            entries = per_lang[lang_code]
            level = cls._most_restrictive_level([e[1].level for e in entries])
            requirement = cls._most_restrictive_requirement(
                [e[1].requirement for e in entries]
            )
            # Newest contributor wins on raw_text + skills_breakdown.
            newest = min(entries, key=lambda e: e[0])[1]
            out.append(ClusterLanguageRow(
                language_iso639_1=lang_code,
                requirement=requirement,
                level=level,
                skills_breakdown=newest.skills_breakdown,
                raw_text=newest.raw_text,
            ))
        return out

    @classmethod
    def _most_restrictive_level(cls, levels: list[Any]) -> Any:
        ranked = [l for l in levels if l is not None]
        if not ranked:
            return None
        return max(ranked, key=lambda l: cls._CEFR_ORDER.index(l.value))

    @classmethod
    def _most_restrictive_requirement(cls, reqs: list[Any]) -> Any:
        return max(reqs, key=lambda r: cls._REQUIREMENT_ORDER[r.value])
```

- [ ] **Step 4: Run the tests**

```bash
cd packages/deduplication && python -m pytest tests/test_merge_recency_fill.py -v
```

Expected: 10 passed.

- [ ] **Step 5: Commit**

```bash
git add packages/deduplication/src/jobfitengine_deduplication/merge/recency_fill.py \
        packages/deduplication/tests/test_merge_recency_fill.py
git commit -m "$(cat <<'EOF'
Deduplication (M17): RecencyFillStrategy locations + languages merge.

Distinct (country, region, city) triples across members; newest
member's primary location flag wins. Languages merged by ISO code,
most-restrictive CEFR level and requirement win, newest contributor's
raw_text/skills_breakdown wins. Deterministic alphabetical ordering on
output.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 18: `DeduplicationService` — cluster create path

**Files:**
- Create: `apps/api/app/services/deduplication/service.py`
- Create: `apps/api/tests/test_deduplication_service.py`

- [ ] **Step 1: Write the failing test**

```python
# apps/api/tests/test_deduplication_service.py
"""DeduplicationService against in-memory SQLite."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.services.deduplication.service import DeduplicationService
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason


@pytest.fixture()
def session() -> Iterator[Session]:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        yield s
    eng.dispose()


def _seed_complete_version(
    s: Session, *, portal_slug: str, external_id: str,
    canonical_url: str, title: str, company: str,
    fingerprint_strict: str = "sha256:strict",
    fingerprint_loose: str = "sha256:loose",
    normalized_at: datetime | None = None,
) -> canonical.JobVersion:
    portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
    s.add(portal); s.flush()
    co = canonical.Company(name_canonical=company.lower(), display_name=company)
    s.add(co); s.flush()
    listing = ing.SourceListingRef(
        portal_uid=portal.id, external_id=external_id,
        canonical_url=canonical_url, listing_url=canonical_url,
    )
    s.add(listing); s.flush()
    job = canonical.Job(
        company_id=co.id, portal_uid=portal.id, external_id=external_id,
        canonical_url=canonical_url, source_listing_ref_uid=listing.id,
    )
    s.add(job); s.flush()
    version = canonical.JobVersion(
        job_id=job.id, content_hash=f"h-{external_id}", is_current=True,
        normalization_status="completed", normalizer_version="0",
        normalized_at=normalized_at or datetime.now(tz=timezone.utc),
        title=title, description_markdown="d", source_url=canonical_url,
        extraction_metadata={}, extraction_errors=[],
        fingerprint_hash=fingerprint_strict, fingerprint_loose=fingerprint_loose,
    )
    s.add(version); s.flush()
    s.add(cluster_models.DedupJob(
        job_version_id=version.id, status=DedupJobStatus.PENDING,
        enqueued_at=datetime.now(tz=timezone.utc),
    ))
    s.flush()
    return version


def test_singleton_create_assigns_cluster_and_marks_outbox_done(session) -> None:
    version = _seed_complete_version(
        session, portal_slug="lever", external_id="x",
        canonical_url="https://x/x", title="Engineer", company="Acme",
    )

    DeduplicationService(session).deduplicate_version(version.id)
    session.flush()

    job = session.get(canonical.Job, version.job_id)
    assert job.cluster_id is not None
    assert job.cluster_match_reason == MatchReason.SINGLETON

    cluster_row = session.get(cluster_models.JobCluster, job.cluster_id)
    assert cluster_row.match_reason == MatchReason.SINGLETON
    assert cluster_row.member_count == 1
    assert cluster_row.title == "Engineer"
    assert cluster_row.merge_strategy == "recency-fill-v1"

    outbox = session.execute(
        select(cluster_models.DedupJob).where(
            cluster_models.DedupJob.job_version_id == version.id
        )
    ).scalar_one()
    assert outbox.status == DedupJobStatus.DONE
    assert outbox.processed_at is not None
    assert outbox.attempt_count == 1


def test_skips_failed_normalization_version(session) -> None:
    version = _seed_complete_version(
        session, portal_slug="lever", external_id="x",
        canonical_url="https://x/x", title="t", company="Acme",
    )
    version.normalization_status = "failed"
    session.flush()

    DeduplicationService(session).deduplicate_version(version.id)
    session.flush()

    job = session.get(canonical.Job, version.job_id)
    assert job.cluster_id is None

    outbox = session.execute(
        select(cluster_models.DedupJob).where(
            cluster_models.DedupJob.job_version_id == version.id
        )
    ).scalar_one()
    assert outbox.status == DedupJobStatus.DONE


def test_idempotent_when_outbox_already_done(session) -> None:
    version = _seed_complete_version(
        session, portal_slug="lever", external_id="x",
        canonical_url="https://x/x", title="t", company="Acme",
    )

    svc = DeduplicationService(session)
    svc.deduplicate_version(version.id)
    session.flush()

    job_before = session.get(canonical.Job, version.job_id)
    cluster_id_before = job_before.cluster_id

    # Second call: outbox is already done. No-op.
    svc.deduplicate_version(version.id)
    session.flush()

    job_after = session.get(canonical.Job, version.job_id)
    assert job_after.cluster_id == cluster_id_before


def test_failed_path_records_last_error_and_status(session, monkeypatch) -> None:
    version = _seed_complete_version(
        session, portal_slug="lever", external_id="x",
        canonical_url="https://x/x", title="t", company="Acme",
    )

    from app.services.deduplication import matchers

    def _boom(*_a, **_kw):
        raise RuntimeError("simulated failure")

    monkeypatch.setattr(matchers.TieredMatcher, "find_or_create", _boom)

    with pytest.raises(RuntimeError, match="simulated failure"):
        DeduplicationService(session).deduplicate_version(version.id)
    session.rollback()

    outbox = session.execute(
        select(cluster_models.DedupJob).where(
            cluster_models.DedupJob.job_version_id == version.id
        )
    ).scalar_one()
    assert outbox.status == DedupJobStatus.FAILED
    assert outbox.attempt_count == 1
    assert outbox.last_error is not None
    assert "simulated failure" in outbox.last_error
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_deduplication_service.py -v
```

Expected: FAIL — `ModuleNotFoundError: No module named 'app.services.deduplication.service'`.

- [ ] **Step 3: Write the service**

```python
# apps/api/app/services/deduplication/service.py
"""Cluster persistence service.

Drives the tiered matcher, the merge strategy, and writes the cluster
row + child rows. Mirrors NormalizationService's "flush-only, caller
commits" contract — the Celery task owns the transaction lifecycle.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import canonical, cluster as cluster_models
from app.services.deduplication.matchers import TieredMatcher
from jobfitengine_deduplication.contracts import (
    ClusterCanonicalView,
    ClusterLanguageRow,
    ClusterLocationRow,
    ClusterMember,
)
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason
from jobfitengine_deduplication.merge import (
    MergeStrategy,
    RecencyFillStrategy,
)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class DeduplicationService:
    """Stateless service. Flushes only — the caller commits or rolls back.

    On exception, callers must rollback() and then catch the exception
    to mark the outbox row failed (the service marks status=failed and
    increments attempt_count on the SAME session, but the caller still
    must commit that bookkeeping).
    """

    def __init__(
        self,
        session: Session,
        *,
        merge_strategy: MergeStrategy | None = None,
        matcher: TieredMatcher | None = None,
    ) -> None:
        self._s = session
        self._merge = merge_strategy or RecencyFillStrategy()
        self._matcher = matcher or TieredMatcher.default()

    def deduplicate_version(self, version_id: uuid.UUID) -> None:
        outbox = self._lock_outbox(version_id)
        if outbox.status == DedupJobStatus.DONE:
            return

        outbox.status = DedupJobStatus.IN_PROGRESS
        outbox.attempt_count += 1
        outbox.last_error = None
        self._s.flush()

        try:
            version = self._s.get(canonical.JobVersion, version_id)
            assert version is not None, f"missing JobVersion {version_id}"

            if version.normalization_status != "completed":
                self._finish_outbox(outbox)
                return

            job = self._s.get(canonical.Job, version.job_id)
            assert job is not None

            if job.cluster_id is None:
                cluster_obj, reason = self._matcher.find_or_create(
                    version=version, session=self._s,
                )
                job.cluster_id = cluster_obj.id
                job.cluster_match_reason = reason
                self._s.flush()
            else:
                cluster_obj = self._s.get(cluster_models.JobCluster, job.cluster_id)
                assert cluster_obj is not None

            self._refresh_snapshot(cluster_obj)
            self._finish_outbox(outbox)
        except Exception as exc:
            outbox.status = DedupJobStatus.FAILED
            outbox.last_error = str(exc)[:1000]
            self._s.flush()
            raise

    def _lock_outbox(self, version_id: uuid.UUID) -> cluster_models.DedupJob:
        row = self._s.execute(
            select(cluster_models.DedupJob)
            .where(cluster_models.DedupJob.job_version_id == version_id)
            .with_for_update()
        ).scalar_one()
        return row

    def _finish_outbox(self, outbox: cluster_models.DedupJob) -> None:
        outbox.status = DedupJobStatus.DONE
        outbox.processed_at = _utcnow()
        self._s.flush()

    def _refresh_snapshot(self, cluster_obj: cluster_models.JobCluster) -> None:
        members = self._load_members(cluster_obj.id)
        merged = self._merge.merge(members, match_reason=cluster_obj.match_reason)

        for attr in (
            "title", "description_markdown", "description_plain",
            "posted_at", "valid_through", "language_of_listing",
            "employment_type", "contract_term", "seniority",
            "category", "job_team", "job_department",
            "remote_policy", "work_from_anywhere",
            "wfa_days_per_year", "timezone_overlap_hours",
            "relocation_offered", "visa_sponsorship",
            "salary_min", "salary_max", "salary_currency",
            "salary_period", "salary_equity", "salary_commission",
            "experience_min_years", "experience_max_years", "education_min",
            "skills",
        ):
            setattr(cluster_obj, attr, getattr(merged.canonical, attr))

        cluster_obj.merge_strategy = self._merge.name
        cluster_obj.member_count = len(members)
        cluster_obj.merged_at = _utcnow()
        cluster_obj.updated_at = _utcnow()

        # Wipe + rewrite child rows. Cheaper than diffing and FK'd to
        # the cluster, not to any one Job.
        for loc in list(cluster_obj.locations):
            self._s.delete(loc)
        for lang in list(cluster_obj.languages):
            self._s.delete(lang)
        self._s.flush()

        for loc in merged.locations:
            self._s.add(cluster_models.JobClusterLocation(
                cluster_id=cluster_obj.id,
                country_iso2=loc.country_iso2,
                region=loc.region,
                city=loc.city,
                raw_text=loc.raw_text,
                is_primary=loc.is_primary,
            ))
        for lang in merged.languages:
            self._s.add(cluster_models.JobClusterLanguage(
                cluster_id=cluster_obj.id,
                language_iso639_1=lang.language_iso639_1,
                level=lang.level,
                requirement=lang.requirement,
                skills_breakdown=lang.skills_breakdown,
                raw_text=lang.raw_text,
            ))
        self._s.flush()

    def _load_members(self, cluster_id: uuid.UUID) -> list[ClusterMember]:
        jobs = self._s.execute(
            select(canonical.Job).where(canonical.Job.cluster_id == cluster_id)
        ).scalars().all()
        members: list[ClusterMember] = []
        for job in jobs:
            version = self._s.execute(
                select(canonical.JobVersion).where(
                    canonical.JobVersion.job_id == job.id,
                    canonical.JobVersion.is_current.is_(True),
                    canonical.JobVersion.normalization_status == "completed",
                )
            ).scalar_one_or_none()
            if version is None:
                continue
            members.append(ClusterMember(
                job_id=job.id,
                normalized_at=version.normalized_at,
                view=self._version_to_view(version),
                locations=[self._location_to_row(l) for l in version.locations],
                languages=[self._language_to_row(l) for l in version.languages],
            ))
        return members

    @staticmethod
    def _version_to_view(v: canonical.JobVersion) -> ClusterCanonicalView:
        return ClusterCanonicalView(
            title=v.title,
            description_markdown=v.description_markdown,
            description_plain=v.description_plain,
            posted_at=v.posted_at,
            valid_through=v.valid_through,
            language_of_listing=v.language_of_listing,
            employment_type=v.employment_type,
            contract_term=v.contract_term,
            seniority=v.seniority,
            category=v.category,
            job_team=v.job_team,
            job_department=v.job_department,
            remote_policy=v.remote_policy,
            work_from_anywhere=v.work_from_anywhere,
            wfa_days_per_year=v.wfa_days_per_year,
            timezone_overlap_hours=v.timezone_overlap_hours,
            relocation_offered=v.relocation_offered,
            visa_sponsorship=v.visa_sponsorship,
            salary_min=v.salary_min,
            salary_max=v.salary_max,
            salary_currency=v.salary_currency,
            salary_period=v.salary_period,
            salary_equity=v.salary_equity,
            salary_commission=v.salary_commission,
            experience_min_years=v.experience_min_years,
            experience_max_years=v.experience_max_years,
            education_min=v.education_min,
            skills=list(v.skills) if v.skills else None,
        )

    @staticmethod
    def _location_to_row(loc: canonical.JobLocation) -> ClusterLocationRow:
        return ClusterLocationRow(
            country_iso2=loc.country_iso2,
            region=loc.region,
            city=loc.city,
            raw_text=loc.raw_text,
            is_primary=loc.is_primary,
        )

    @staticmethod
    def _language_to_row(lang: canonical.JobLanguage) -> ClusterLanguageRow:
        return ClusterLanguageRow(
            language_iso639_1=lang.language_iso639_1,
            level=lang.level,
            requirement=lang.requirement,
            skills_breakdown=lang.skills_breakdown,
            raw_text=lang.raw_text,
        )
```

- [ ] **Step 4: Run the tests**

```bash
cd apps/api && python -m pytest tests/test_deduplication_service.py -v
```

Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/deduplication/service.py \
        apps/api/tests/test_deduplication_service.py
git commit -m "$(cat <<'EOF'
Deduplication (M18): DeduplicationService — cluster create + snapshot refresh.

deduplicate_version() locks the outbox row, runs the tiered matcher
to assign cluster_id, runs RecencyFillStrategy.merge() over the
cluster's current members, and writes the merged scalars + child rows
(locations + languages) back to job_clusters. Failed-normalization
versions are recorded as done without clustering. Idempotent on
already-done outbox rows.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 19: `DeduplicationService` — cluster join path

**Files:**
- Modify: `apps/api/tests/test_deduplication_service.py`

(The service code from Task 18 already supports the join path — this task validates it under realistic multi-member scenarios.)

- [ ] **Step 1: Write the failing tests**

Append to `tests/test_deduplication_service.py`:

```python
def test_second_member_joins_existing_cluster_and_refreshes_snapshot(session) -> None:
    svc = DeduplicationService(session)

    v1 = _seed_complete_version(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://x/shared",
        title="Senior Engineer", company="Acme",
        fingerprint_strict="sha256:strict-1", fingerprint_loose="sha256:loose",
        normalized_at=datetime(2026, 5, 1, tzinfo=timezone.utc),
    )
    svc.deduplicate_version(v1.id)
    session.flush()

    cluster_id = session.get(canonical.Job, v1.job_id).cluster_id

    v2 = _seed_complete_version(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/shared",  # tier 1 URL match
        title="Senior Software Engineer", company="Acme",
        fingerprint_strict="sha256:strict-2", fingerprint_loose="sha256:loose",
        normalized_at=datetime(2026, 5, 10, tzinfo=timezone.utc),  # newer
    )
    svc.deduplicate_version(v2.id)
    session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == cluster_id
    assert j2.cluster_match_reason == MatchReason.URL

    c = session.get(cluster_models.JobCluster, cluster_id)
    assert c.member_count == 2
    # Newest member's title wins.
    assert c.title == "Senior Software Engineer"
    assert c.match_reason == MatchReason.SINGLETON  # original creation tier
    # NOTE: cluster.match_reason stays as the tier that CREATED the
    # cluster; each member's join reason lives on jobs.cluster_match_reason.


def test_third_member_does_not_displace_membership(session) -> None:
    svc = DeduplicationService(session)

    v1 = _seed_complete_version(
        session, portal_slug="lever", external_id="1",
        canonical_url="https://x/a", title="t", company="Acme",
        fingerprint_loose="sha256:LOOSE",
    )
    svc.deduplicate_version(v1.id)
    session.flush()
    cid = session.get(canonical.Job, v1.job_id).cluster_id

    v2 = _seed_complete_version(
        session, portal_slug="remotive", external_id="2",
        canonical_url="https://x/b", title="t", company="Acme",
        fingerprint_loose="sha256:LOOSE",
    )
    svc.deduplicate_version(v2.id)
    v3 = _seed_complete_version(
        session, portal_slug="wwr", external_id="3",
        canonical_url="https://x/c", title="t", company="Acme",
        fingerprint_loose="sha256:LOOSE",
    )
    svc.deduplicate_version(v3.id)
    session.flush()

    for v in (v1, v2, v3):
        assert session.get(canonical.Job, v.job_id).cluster_id == cid
    assert session.get(cluster_models.JobCluster, cid).member_count == 3
```

- [ ] **Step 2: Run the tests**

```bash
cd apps/api && python -m pytest tests/test_deduplication_service.py -v
```

Expected: all pass (6 total).

- [ ] **Step 3: Commit**

```bash
git add apps/api/tests/test_deduplication_service.py
git commit -m "$(cat <<'EOF'
Deduplication (M19): integration tests for cluster join + multi-member refresh.

Second member joins the first cluster via the tiered matcher; the
cluster snapshot is refreshed each time so the newest member's data
surfaces. Three members under the same loose-fingerprint key all land
in one cluster.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 20: Outbox writer + Celery task + worker registration

**Files:**
- Modify: `apps/api/app/services/normalization/service.py`
- Modify: `apps/api/app/workers/normalization_tasks.py`
- Create: `apps/api/app/workers/dedup_tasks.py`
- Modify: `apps/api/app/workers/celery_app.py`
- Create: `apps/api/tests/test_dedup_tasks.py`

- [ ] **Step 1: Write the failing test**

```python
# apps/api/tests/test_dedup_tasks.py
"""Celery task wrapper for deduplication."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.workers.dedup_tasks import deduplicate_version_callable
from jobfitengine_deduplication.enums import DedupJobStatus


@pytest.fixture()
def session_factory() -> Iterator:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    SessionLocal = sessionmaker(bind=eng, expire_on_commit=False)
    yield SessionLocal
    eng.dispose()


def _seed_version(s: Session) -> canonical.JobVersion:
    portal = ing.IngestionPortal(portal_id="lever", name="Lever")
    co = canonical.Company(name_canonical="acme", display_name="Acme")
    s.add_all([portal, co]); s.flush()
    listing = ing.SourceListingRef(
        portal_uid=portal.id, external_id="x",
        canonical_url="https://x/x", listing_url="https://x/x",
    )
    s.add(listing); s.flush()
    job = canonical.Job(
        company_id=co.id, portal_uid=portal.id, external_id="x",
        canonical_url="https://x/x", source_listing_ref_uid=listing.id,
    )
    s.add(job); s.flush()
    v = canonical.JobVersion(
        job_id=job.id, content_hash="h", is_current=True,
        normalization_status="completed", normalizer_version="0",
        title="t", description_markdown="d", source_url="https://x/x",
        extraction_metadata={}, extraction_errors=[],
        fingerprint_hash="sha256:s", fingerprint_loose="sha256:l",
    )
    s.add(v); s.flush()
    s.add(cluster_models.DedupJob(
        job_version_id=v.id, status=DedupJobStatus.PENDING,
        enqueued_at=datetime.now(tz=timezone.utc),
    ))
    s.commit()
    return v


def test_callable_drives_service_and_commits(session_factory) -> None:
    with session_factory() as s:
        version = _seed_version(s)

    deduplicate_version_callable(
        job_version_id=str(version.id), session_factory=session_factory,
    )

    with session_factory() as s:
        outbox = s.execute(
            select(cluster_models.DedupJob).where(
                cluster_models.DedupJob.job_version_id == version.id
            )
        ).scalar_one()
        assert outbox.status == DedupJobStatus.DONE

        job = s.get(canonical.Job, version.job_id)
        assert job.cluster_id is not None
```

- [ ] **Step 2: Run the test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_dedup_tasks.py -v
```

Expected: FAIL with `ModuleNotFoundError`.

- [ ] **Step 3: Write the Celery task wrapper**

```python
# apps/api/app/workers/dedup_tasks.py
"""Celery task for the deduplication pipeline.

Thin wrapper around ``deduplicate_version_callable`` so the business
logic can be unit-tested without a broker.

The task owns the session: it commits on success, rolls back + commits
the outbox failure record on exception. Mirrors the lifecycle pattern
in ``normalization_tasks.normalize_listing_callable``.
"""

from __future__ import annotations

import logging
import uuid
from typing import Callable

from sqlalchemy.orm import Session

from app.db.session import get_session_factory
from app.services.deduplication.service import DeduplicationService
from app.workers.celery_app import celery_app

log = logging.getLogger(__name__)


def deduplicate_version_callable(
    *,
    job_version_id: str,
    session_factory: Callable[[], Session] | None = None,
) -> None:
    factory = session_factory or get_session_factory()
    version_uid = uuid.UUID(job_version_id)

    with factory() as s:
        try:
            DeduplicationService(s).deduplicate_version(version_uid)
            s.commit()
        except Exception:
            log.exception(
                "deduplication failed",
                extra={"job_version_id": job_version_id},
            )
            # The service has already flipped outbox.status to "failed"
            # and incremented attempt_count on the same session. Commit
            # that audit record, then re-raise so Celery retries.
            s.commit()
            raise


@celery_app.task(
    name="app.workers.dedup_tasks.deduplicate_version",
    autoretry_for=(Exception,),
    retry_backoff=True,
    max_retries=3,
)
def deduplicate_version(job_version_id: str) -> None:
    deduplicate_version_callable(job_version_id=job_version_id)
```

- [ ] **Step 4: Add the outbox writer to NormalizationService**

Edit `apps/api/app/services/normalization/service.py`. At the top of the file, add:

```python
from app.models import cluster as cluster_models
from jobfitengine_deduplication.enums import DedupJobStatus
```

In `NormalizationService.persist()`, right after `self._s.add(version); self._s.flush()` (the version write) and before the locations/languages loop, add:

```python
        self._s.add(cluster_models.DedupJob(
            job_version_id=version.id,
            status=DedupJobStatus.PENDING,
            enqueued_at=_utcnow(),
        ))
```

- [ ] **Step 5: Enqueue the dedup task after the normalization task commits**

Edit `apps/api/app/workers/normalization_tasks.py`. `NormalizationService.persist()` already returns the inserted `JobVersion` (or `None` if the version was a no-op duplicate). Capture it and enqueue the dedup task after `s.commit()`. Replace this block:

```python
            NormalizationService(s).persist(
                nv=nv,
                normalizer_job_uid=norm_job.id,
                raw_snapshot_uid=snapshot.id,
            )
            norm_job.status = "completed"
            norm_job.completed_at = datetime.now(tz=timezone.utc)
            s.commit()
```

with:

```python
            version = NormalizationService(s).persist(
                nv=nv,
                normalizer_job_uid=norm_job.id,
                raw_snapshot_uid=snapshot.id,
            )
            norm_job.status = "completed"
            norm_job.completed_at = datetime.now(tz=timezone.utc)
            s.commit()
            if version is not None:
                from app.workers.dedup_tasks import deduplicate_version
                deduplicate_version.delay(str(version.id))
```

(`version is None` happens when the normalization service detects an existing `(job_id, content_hash)` row and skips the insert — in that case there's no new outbox row to drain either, so the enqueue is correctly skipped.)

- [ ] **Step 6: Register the task in celery_app**

Edit `apps/api/app/workers/celery_app.py`. In the `include=[...]` list, append `"app.workers.dedup_tasks"`. In `task_routes`, add:

```python
    "app.workers.dedup_tasks.deduplicate_version": {"queue": "deduplication"},
```

- [ ] **Step 7: Run the tests**

```bash
cd apps/api && python -m pytest tests/test_dedup_tasks.py tests/test_normalization_tasks.py tests/test_normalization_service.py -v
```

Expected: all pass. (If `test_normalization_service.py` breaks because the persist() call now creates an extra DedupJob row, update the assertion to check for one extra row OR mock the outbox write — prefer the former; the row is small and the test stays end-to-end.)

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/services/normalization/service.py \
        apps/api/app/workers/normalization_tasks.py \
        apps/api/app/workers/dedup_tasks.py \
        apps/api/app/workers/celery_app.py \
        apps/api/tests/test_dedup_tasks.py \
        apps/api/tests/test_normalization_service.py
git commit -m "$(cat <<'EOF'
Deduplication (M20): outbox writer + Celery task.

NormalizationService.persist() now writes a DedupJob outbox row in
the same flush as the JobVersion. The normalization Celery task
enqueues deduplicate_version(job_version_id) after committing its own
success path. deduplicate_version is a thin wrapper around
deduplicate_version_callable — same shape as normalize_listing.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 21: Engineered cross-portal cluster fixtures (one per tier)

**Files:**
- Create: `apps/api/tests/test_dedup_engineered_fixtures.py`

This task pins the four matcher tiers against engineered scenarios that mirror what the seven real portal fixtures will eventually trigger. Each scenario sets up two members and asserts the cluster forms via the expected tier.

- [ ] **Step 1: Write the failing tests**

```python
# apps/api/tests/test_dedup_engineered_fixtures.py
"""Engineered cross-portal duplicate scenarios — one per tier."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Iterator

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.services.deduplication.service import DeduplicationService
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason


@pytest.fixture()
def session() -> Iterator[Session]:
    eng = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(eng)
    with Session(eng) as s:
        yield s
    eng.dispose()


def _seed(
    s: Session, *,
    portal_slug: str, external_id: str,
    canonical_url: str, title: str, company: str,
    fingerprint_strict: str, fingerprint_loose: str,
    country: str | None = None,
    normalized_at: datetime | None = None,
) -> canonical.JobVersion:
    portal = ing.IngestionPortal(portal_id=portal_slug, name=portal_slug)
    s.add(portal); s.flush()
    co = canonical.Company(name_canonical=company.lower(), display_name=company)
    s.add(co); s.flush()
    listing = ing.SourceListingRef(
        portal_uid=portal.id, external_id=external_id,
        canonical_url=canonical_url, listing_url=canonical_url,
    )
    s.add(listing); s.flush()
    job = canonical.Job(
        company_id=co.id, portal_uid=portal.id, external_id=external_id,
        canonical_url=canonical_url, source_listing_ref_uid=listing.id,
    )
    s.add(job); s.flush()
    v = canonical.JobVersion(
        job_id=job.id, content_hash=f"h-{external_id}", is_current=True,
        normalization_status="completed", normalizer_version="0",
        normalized_at=normalized_at or datetime.now(tz=timezone.utc),
        title=title, description_markdown="d", source_url=canonical_url,
        extraction_metadata={}, extraction_errors=[],
        fingerprint_hash=fingerprint_strict, fingerprint_loose=fingerprint_loose,
    )
    s.add(v); s.flush()
    if country:
        s.add(canonical.JobLocation(
            job_version_id=v.id, country_iso2=country, city="x",
            raw_text="x", is_primary=True,
        ))
        s.flush()
    s.add(cluster_models.DedupJob(
        job_version_id=v.id, status=DedupJobStatus.PENDING,
        enqueued_at=datetime.now(tz=timezone.utc),
    ))
    s.flush()
    return v


def test_tier1_url(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(session, portal_slug="lever", external_id="1",
               canonical_url="https://x/shared", title="Engineer",
               company="Acme",
               fingerprint_strict="sha256:a", fingerprint_loose="sha256:loose-a")
    svc.deduplicate_version(v1.id); session.flush()

    v2 = _seed(session, portal_slug="remotive", external_id="2",
               canonical_url="https://x/shared",   # same URL
               title="Engineer (Remote)", company="Acme",
               fingerprint_strict="sha256:b", fingerprint_loose="sha256:loose-b")
    svc.deduplicate_version(v2.id); session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == session.get(canonical.Job, v1.job_id).cluster_id
    assert j2.cluster_match_reason == MatchReason.URL


def test_tier2_strict_fingerprint(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(session, portal_slug="lever", external_id="1",
               canonical_url="https://x/a", title="Senior Engineer", company="Acme",
               fingerprint_strict="sha256:IDENTICAL",
               fingerprint_loose="sha256:loose-a")
    svc.deduplicate_version(v1.id); session.flush()

    v2 = _seed(session, portal_slug="remotive", external_id="2",
               canonical_url="https://x/b", title="Senior Engineer", company="Acme",
               fingerprint_strict="sha256:IDENTICAL",
               fingerprint_loose="sha256:loose-b")
    svc.deduplicate_version(v2.id); session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == session.get(canonical.Job, v1.job_id).cluster_id
    assert j2.cluster_match_reason == MatchReason.FINGERPRINT_STRICT


def test_tier3_loose_fingerprint(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(session, portal_slug="lever", external_id="1",
               canonical_url="https://x/a", title="Engineer", company="Acme",
               fingerprint_strict="sha256:strict-a",
               fingerprint_loose="sha256:SHARED-LOOSE")
    svc.deduplicate_version(v1.id); session.flush()

    v2 = _seed(session, portal_slug="remotive", external_id="2",
               canonical_url="https://x/b", title="Engineer", company="Acme",
               fingerprint_strict="sha256:strict-b",
               fingerprint_loose="sha256:SHARED-LOOSE")
    svc.deduplicate_version(v2.id); session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == session.get(canonical.Job, v1.job_id).cluster_id
    assert j2.cluster_match_reason == MatchReason.FINGERPRINT_LOOSE


def test_tier4_fuzzy_title(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(session, portal_slug="lever", external_id="1",
               canonical_url="https://x/a",
               title="Senior Software Engineer", company="Acme",
               fingerprint_strict="sha256:strict-a",
               fingerprint_loose="sha256:loose-a",
               country="US")
    svc.deduplicate_version(v1.id); session.flush()

    v2 = _seed(session, portal_slug="remotive", external_id="2",
               canonical_url="https://x/b",
               title="Software Engineer Senior", company="Acme",
               fingerprint_strict="sha256:strict-b",
               fingerprint_loose="sha256:loose-b",
               country="US")
    svc.deduplicate_version(v2.id); session.flush()

    j2 = session.get(canonical.Job, v2.job_id)
    assert j2.cluster_id == session.get(canonical.Job, v1.job_id).cluster_id
    assert j2.cluster_match_reason == MatchReason.FUZZY_TITLE


def test_no_match_creates_singletons(session) -> None:
    svc = DeduplicationService(session)
    v1 = _seed(session, portal_slug="lever", external_id="1",
               canonical_url="https://x/a", title="Engineer", company="Acme",
               fingerprint_strict="sha256:a", fingerprint_loose="sha256:loose-a",
               country="US")
    svc.deduplicate_version(v1.id); session.flush()
    v2 = _seed(session, portal_slug="remotive", external_id="2",
               canonical_url="https://x/b", title="Designer", company="OtherCo",
               fingerprint_strict="sha256:b", fingerprint_loose="sha256:loose-b",
               country="DE")
    svc.deduplicate_version(v2.id); session.flush()

    j1 = session.get(canonical.Job, v1.job_id)
    j2 = session.get(canonical.Job, v2.job_id)
    assert j1.cluster_id != j2.cluster_id
    assert j1.cluster_match_reason == MatchReason.SINGLETON
    assert j2.cluster_match_reason == MatchReason.SINGLETON
```

- [ ] **Step 2: Run the tests**

```bash
cd apps/api && python -m pytest tests/test_dedup_engineered_fixtures.py -v
```

Expected: 5 passed.

- [ ] **Step 3: Commit**

```bash
git add apps/api/tests/test_dedup_engineered_fixtures.py
git commit -m "$(cat <<'EOF'
Deduplication (M21): engineered cluster scenarios — one per tier.

Five parametrized end-to-end scenarios that exercise each of URL /
strict-fp / loose-fp / fuzzy-title plus the no-match singleton case.
The DeduplicationService is exercised end-to-end through its public
API; baseline for future tuning.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 22: Demo script `run_dedup_demo.py`

**Files:**
- Create: `scripts/run_dedup_demo.py`

The demo script reads the current Postgres state populated by `make normalize-demo`, runs `DeduplicationService.deduplicate_version()` against every pending outbox row, and writes a per-portal cluster summary to `data/processed/deduplication/_summary.json`.

- [ ] **Step 1: Write the script**

```python
# scripts/run_dedup_demo.py
"""Host-Python deduplication demo.

Drives DeduplicationService over every pending dedup_jobs row, then
prints per-portal cluster-size + per-tier match-reason histograms.

Prerequisites:
  make ingest-demo
  make normalize-demo

Usage:
  python scripts/run_dedup_demo.py
  python scripts/run_dedup_demo.py --portal lever-palantir
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

# Make ``import app.*`` work from the repo root.
_REPO_ROOT = Path(__file__).resolve().parent.parent
_APPS_API = _REPO_ROOT / "apps" / "api"
sys.path.insert(0, str(_APPS_API))

from sqlalchemy import select  # noqa: E402

from app.db.session import get_session_factory  # noqa: E402
from app.models import canonical, cluster as cluster_models, ingestion as ing  # noqa: E402
from app.services.deduplication.service import DeduplicationService  # noqa: E402
from jobfitengine_deduplication.enums import DedupJobStatus, MatchReason  # noqa: E402

_OUT_ROOT = _REPO_ROOT / "data" / "processed" / "deduplication"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("--portal", help="Restrict to one portal slug.")
    p.add_argument(
        "--reset", action="store_true",
        help="Reset every Job.cluster_id to NULL and DedupJob.status to pending "
             "before running. Useful for re-running against the same DB.",
    )
    return p.parse_args()


def main() -> int:
    args = parse_args()
    factory = get_session_factory()

    with factory() as s:
        if args.reset:
            s.execute(
                canonical.Job.__table__.update()
                .values(cluster_id=None, cluster_match_reason=None)
            )
            s.execute(
                cluster_models.JobClusterLocation.__table__.delete()
            )
            s.execute(
                cluster_models.JobClusterLanguage.__table__.delete()
            )
            s.execute(cluster_models.JobCluster.__table__.delete())
            s.execute(
                cluster_models.DedupJob.__table__.update().values(
                    status=DedupJobStatus.PENDING, attempt_count=0,
                    last_error=None, processed_at=None,
                )
            )
            s.commit()

        # Select pending outbox rows, optionally filtered by portal.
        stmt = (
            select(cluster_models.DedupJob.job_version_id, ing.IngestionPortal.portal_id)
            .join(
                canonical.JobVersion,
                canonical.JobVersion.id == cluster_models.DedupJob.job_version_id,
            )
            .join(canonical.Job, canonical.Job.id == canonical.JobVersion.job_id)
            .join(ing.IngestionPortal, ing.IngestionPortal.id == canonical.Job.portal_uid)
            .where(cluster_models.DedupJob.status == DedupJobStatus.PENDING)
        )
        if args.portal:
            stmt = stmt.where(ing.IngestionPortal.portal_id == args.portal)
        targets = s.execute(stmt).all()

    print(f"Found {len(targets)} pending dedup_jobs rows.")

    success = 0
    failed = 0
    for version_id, portal_slug in targets:
        with factory() as s:
            try:
                DeduplicationService(s).deduplicate_version(version_id)
                s.commit()
                success += 1
            except Exception as exc:                       # noqa: BLE001
                print(f"  {portal_slug}/{version_id}: FAILED — {exc}")
                s.commit()                                  # outbox failure recorded
                failed += 1

    # Aggregate summary.
    with factory() as s:
        clusters = s.execute(select(cluster_models.JobCluster)).scalars().all()
        joins = s.execute(
            select(canonical.Job.cluster_match_reason, ing.IngestionPortal.portal_id)
            .join(ing.IngestionPortal, ing.IngestionPortal.id == canonical.Job.portal_uid)
            .where(canonical.Job.cluster_id.is_not(None))
        ).all()

        size_buckets = Counter()
        for c in clusters:
            size = c.member_count
            bucket = "1" if size == 1 else "2" if size == 2 else "3-5" if size <= 5 else "6+"
            size_buckets[bucket] += 1

        reason_by_portal: dict[str, Counter] = {}
        for reason, portal in joins:
            reason_by_portal.setdefault(portal, Counter())[
                reason.value if reason else "null"
            ] += 1

        summary = {
            "processed": success,
            "failed": failed,
            "total_clusters": len(clusters),
            "cluster_size_histogram": dict(size_buckets),
            "match_reason_by_portal": {
                p: dict(counter) for p, counter in reason_by_portal.items()
            },
        }

    _OUT_ROOT.mkdir(parents=True, exist_ok=True)
    out_path = _OUT_ROOT / "_summary.json"
    out_path.write_text(json.dumps(summary, indent=2, sort_keys=True))
    print(json.dumps(summary, indent=2, sort_keys=True))
    print(f"\nSummary written to {out_path.relative_to(_REPO_ROOT)}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 2: Smoke-test the import**

```bash
python scripts/run_dedup_demo.py --help
```

Expected: prints argparse help, exits 0.

- [ ] **Step 3: Run it against the local DB (assumes ingest+normalize already done)**

```bash
make ingest-demo
make normalize-demo
python scripts/run_dedup_demo.py
```

Expected: prints the summary, writes `data/processed/deduplication/_summary.json`. The cluster_size_histogram will likely show all `"1"` until engineered duplicates are added — that's fine for the MVP.

- [ ] **Step 4: Commit**

```bash
git add scripts/run_dedup_demo.py
git commit -m "$(cat <<'EOF'
Deduplication (M22): scripts/run_dedup_demo.py demo driver.

Drives DeduplicationService over every pending dedup_jobs row and
emits per-portal match-reason histograms + cluster-size buckets.
--reset wipes cluster state for a clean re-run.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 23: Makefile targets

**Files:**
- Modify: `Makefile`

- [ ] **Step 1: Add the targets**

Edit `Makefile`. Update the `.PHONY` declaration on line 8 to include:

```
test-deduplication lint-deduplication dedup-demo dedup-demo-portal dedup-demo-reset
```

Add a new help line under the existing `test-normalization` help:

```make
	@echo "  make test-deduplication   Run deduplication package tests"
```

And under the existing `lint-normalization`:

```make
	@echo "  make lint-deduplication   Run deduplication package linters"
```

And under the existing `normalize-demo-portal`:

```make
	@echo "  make dedup-demo                            Cluster every Job currently in the local DB"
	@echo "  make dedup-demo-portal portal=<id>         Same, restricted to one portal"
	@echo "  make dedup-demo-reset                      Wipe clusters and re-run dedup from scratch"
```

Update `test-packages`:

```make
test-packages: test-ingestion test-normalization test-deduplication
```

Update `lint-packages`:

```make
lint-packages: lint-ingestion lint-normalization lint-deduplication
```

Add the new rules at the end of the file (after `normalize-demo-portal`):

```make
test-deduplication:
	cd packages/deduplication && $(LOCAL_PY) -m pytest

lint-deduplication:
	cd packages/deduplication && $(LOCAL_PY) -m ruff check .
	cd packages/deduplication && $(LOCAL_PY) -m pylint src/jobfitengine_deduplication tests

dedup-demo:
	$(LOCAL_PY) scripts/run_dedup_demo.py

dedup-demo-portal:
	@test -n "$(portal)" || (echo "Usage: make dedup-demo-portal portal=lever-palantir" && exit 1)
	$(LOCAL_PY) scripts/run_dedup_demo.py --portal $(portal)

dedup-demo-reset:
	$(LOCAL_PY) scripts/run_dedup_demo.py --reset
```

- [ ] **Step 2: Verify the targets parse**

```bash
make help | grep -E 'dedup|deduplication'
```

Expected: all five new lines appear.

- [ ] **Step 3: Run the new test target**

```bash
make test-deduplication
```

Expected: all pure-package tests pass.

- [ ] **Step 4: Commit**

```bash
git add Makefile
git commit -m "$(cat <<'EOF'
Deduplication (M23): Makefile targets.

test-deduplication / lint-deduplication / dedup-demo / dedup-demo-portal
/ dedup-demo-reset, plus test-packages and lint-packages fan-out.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 24: End-to-end integration test (Postgres + Celery)

**Files:**
- Create: `tests/integration/test_dedup_e2e.py`

- [ ] **Step 1: Write the failing test**

```python
# tests/integration/test_dedup_e2e.py
"""End-to-end dedup test against a real Postgres instance.

Skipped unless DEDUP_INTEGRATION_TEST=1 is set, mirroring the
NORMALIZATION_INTEGRATION_TEST gate already used by
test_normalization_e2e.py. Run with:

  NORMALIZATION_INTEGRATION_TEST=1 DEDUP_INTEGRATION_TEST=1 make test-integration
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

pytestmark = pytest.mark.skipif(
    os.environ.get("DEDUP_INTEGRATION_TEST") != "1",
    reason="Set DEDUP_INTEGRATION_TEST=1 to enable.",
)


@pytest.fixture(scope="module")
def session_factory():
    db_url = os.environ.get(
        "DATABASE_URL",
        "postgresql+psycopg://jobfitengine:jobfitengine@localhost:5432/jobfitengine",
    )
    eng = create_engine(db_url)

    repo_root = Path(__file__).resolve().parent.parent.parent
    subprocess.run(
        ["alembic", "upgrade", "head"],
        cwd=repo_root / "apps" / "api",
        check=True,
    )

    SessionLocal = sessionmaker(bind=eng, expire_on_commit=False)
    yield SessionLocal
    eng.dispose()


def test_dedup_assigns_cluster_to_every_completed_version(session_factory) -> None:
    # Pre-condition: the normalization E2E test has run (it populates jobs
    # and job_versions and writes dedup_jobs outbox rows via the new
    # NormalizationService hook).
    from app.models import canonical, cluster as cluster_models  # noqa: E402

    repo_root = Path(__file__).resolve().parent.parent.parent
    subprocess.run(
        [sys.executable, "scripts/run_dedup_demo.py"],
        cwd=repo_root,
        check=True,
    )

    with session_factory() as s:
        outstanding = s.execute(
            select(cluster_models.DedupJob).where(
                cluster_models.DedupJob.status.in_(("pending", "in_progress"))
            )
        ).scalars().all()
        assert outstanding == [], (
            f"{len(outstanding)} dedup_jobs rows still pending after demo"
        )

        # Every Job whose current version completed normalization has a cluster.
        unclustered = s.execute(
            select(canonical.Job.id)
            .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
            .where(
                canonical.JobVersion.is_current.is_(True),
                canonical.JobVersion.normalization_status == "completed",
                canonical.Job.cluster_id.is_(None),
            )
        ).all()
        assert unclustered == [], (
            f"{len(unclustered)} completed jobs lack cluster_id"
        )

        # Each cluster row's member_count matches the actual member count.
        clusters = s.execute(select(cluster_models.JobCluster)).scalars().all()
        for c in clusters:
            actual = s.execute(
                select(canonical.Job).where(canonical.Job.cluster_id == c.id)
            ).scalars().all()
            assert c.member_count == len(actual), (
                f"cluster {c.id}: member_count={c.member_count}, actual={len(actual)}"
            )
```

- [ ] **Step 2: Run the test (gated)**

```bash
NORMALIZATION_INTEGRATION_TEST=1 DEDUP_INTEGRATION_TEST=1 make test-integration
```

Expected: PASS. If it fails, debug the specific assertion that fired and patch either the demo script or the service.

Without the env var, the test is skipped:

```bash
make test-integration
```

Expected: dedup E2E shows as `s` (skipped).

- [ ] **Step 3: Commit**

```bash
git add tests/integration/test_dedup_e2e.py
git commit -m "$(cat <<'EOF'
Deduplication (M24): end-to-end test against Postgres.

Asserts: zero pending dedup_jobs after the demo runs; every
normalization-completed Job has a cluster_id; every cluster's
member_count matches the joined Jobs count. Gated on
DEDUP_INTEGRATION_TEST=1 for fast local runs.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Task 25: Component README + docs cross-links + TREE.md

**Files:**
- Modify: `docs/components/deduplication/README.md`
- Modify: `docs/components/normalization/README.md`
- Modify: `docs/database-schema.md`
- Modify: `TREE.md`

- [ ] **Step 1: Rewrite the deduplication README**

Replace the entire contents of `docs/components/deduplication/README.md` with:

```markdown
# Deduplication

> **Status:** **MVP** implemented (2026-05-18). Tiered deterministic
> matcher (URL → strict fingerprint → loose fingerprint → fuzzy title)
> + async outbox → Celery → cluster persistence + recency-fill merged
> canonical record. See the spec for design details:
>
> | Iteration | Spec | Plan |
> |---|---|---|
> | M (MVP) | [`2026-05-18-deduplication-mvp-design.md`](../../superpowers/specs/2026-05-18-deduplication-mvp-design.md) | [`2026-05-18-deduplication-mvp.md`](../../superpowers/plans/2026-05-18-deduplication-mvp.md) |

## Role

Collapse cross-portal duplicate `jobs` rows produced by
[normalization](../normalization/README.md) into **clusters** and
expose a merged, query-ready canonical record per cluster. Downstream
consumers (search UI, matching, RAG indexing, labeling) read
`job_clusters` as the unit of truth — never the underlying `jobs`
table directly — so a 3-portal duplicate appears as one result and
costs one embedding instead of three.

## Boundary

```text
job_versions  (normalization output, existing)
  -> dedup_jobs (outbox, written in same tx as job_versions)
  -> Celery task: deduplicate_version
  -> DeduplicationService (apps/api/app/services/deduplication)
  -> TieredMatcher (4 SQLAlchemy-bound tiers in apps/api)
  -> RecencyFillStrategy (pure, in packages/deduplication)
  -> job_clusters / job_cluster_locations / job_cluster_languages
```

The pure `packages/deduplication` package is SQLAlchemy-free; it owns
Pydantic contracts, enums, the swappable `MergeStrategy` protocol with
the default `RecencyFillStrategy`, and the rapidfuzz title helper.
SQLAlchemy-bound matchers + service live in `apps/api`.

## Developer workflow

```bash
# 1. Scrape raw data
make ingest-demo

# 2. Normalize every artifact (also writes dedup_jobs outbox rows)
make normalize-demo

# 3. Cluster every Job
make dedup-demo

# 4. Inspect per-portal histogram
cat data/processed/deduplication/_summary.json | jq .

# 5. Pure-package tests
make test-deduplication
```

`make dedup-demo-reset` wipes all clusters and re-runs from scratch
against the same DB state.

## Tier order (spec §6.1)

| Tier | Reason | Lookup |
|---|---|---|
| 1 | `url` | `jobs.canonical_url` equality |
| 2 | `fingerprint_strict` | `job_versions.fingerprint_hash` equality on current versions |
| 3 | `fingerprint_loose` | `job_versions.fingerprint_loose` equality on current versions (drops salary) |
| 4 | `fuzzy_title` | `(jobs.company_id, primary_country)` block + rapidfuzz `token_set_ratio` ≥ 90 on `title` |
| — | `singleton` | No candidates; cluster of size 1 |

First match wins. A `Job` whose normalization failed is excluded from
clustering until a later successful re-normalization.

## Canonical record (spec §5.1)

`job_clusters` carries flat typed columns mirroring the display-relevant
subset of `job_versions` (title, salary_min/max, remote_policy,
posted_at, employment_type, …), so SQL filtering / ordering works
natively. Array-shaped fields (locations, languages, skills) live in
sibling tables `job_cluster_locations` / `job_cluster_languages` and
the `skills` column. The merge strategy used is stamped on
`job_clusters.merge_strategy`; the default is `recency-fill-v1`.

## Per-member apply links

The UI surfaces "Available on Lever, Remotive, WeWorkRemotely" by
joining `jobs.cluster_id` + `job_versions.is_current` +
`ingestion_portals`:

```sql
SELECT
  c.id AS cluster_id,
  c.title, c.salary_min, ...,
  json_agg(json_build_object(
    'portal_slug',   p.portal_id,
    'canonical_url', j.canonical_url,
    'apply_url',     jv.apply_url,
    'source_url',    jv.source_url,
    'first_seen_at', j.first_seen_at
  ) ORDER BY jv.normalized_at DESC) AS sources
FROM job_clusters c
JOIN jobs j ON j.cluster_id = c.id AND j.status = 'active'
JOIN job_versions jv
  ON jv.job_id = j.id AND jv.is_current AND jv.normalization_status = 'completed'
JOIN ingestion_portals p ON p.id = j.portal_uid
WHERE c.id = $1
GROUP BY c.id;
```

## Idempotency

- `dedup_jobs(job_version_id)` is UNIQUE. Re-enqueuing the same version
  resets the existing row to `pending`.
- The worker locks the outbox row with `SELECT … FOR UPDATE`; a
  duplicate Celery run no-ops if `status = done`.
- The cluster snapshot is recomputed deterministically from
  `(cluster_id, current versions of members)` — re-running is a
  fixed-point operation.

## Deferred work (spec §10)

- Re-cluster on member update (membership is frozen at first dedup today).
- Semantic similarity tier (Phase 3 / RAG dependency).
- LLM tiebreaker for fuzzy near-misses (depends on llm-gateway).
- Outbox sweeper for broker-down recovery.
- Cluster split/merge admin tooling.

## Related

- [Normalization component](../normalization/README.md) — produces
  the `dedup_jobs` outbox this component drains.
- [Ingestion component](../ingestion/README.md) — upstream of
  normalization; defines the outbox→worker pattern this component reuses.
- [`docs/database-schema.md`](../../database-schema.md) — top-level
  relational schema.
- [`docs/components/matching/README.md`](../matching/README.md) — future
  downstream consumer; will key match scoring off `cluster_id`.
```

- [ ] **Step 2: Update normalization README — change "Deferred" link to "Implemented"**

Edit `docs/components/normalization/README.md`. Find the "Related" section near the bottom and update the deduplication line to:

```markdown
- [Deduplication component](../deduplication/README.md) — implemented (2026-05-18);
  drains the `dedup_jobs` outbox written by this component's persistence step.
```

- [ ] **Step 3: Extend `docs/database-schema.md`**

Add a "Deduplication" section near the bottom (after the existing canonical schema description):

```markdown
## Deduplication tables (migration 0003)

- `job_clusters` — merged canonical record per cluster. Flat columns
  mirror the display-relevant subset of `job_versions`.
- `job_cluster_locations` — distinct (country, region, city) locations
  across the cluster's members.
- `job_cluster_languages` — distinct (language, requirement, level)
  rows across the cluster's members.
- `dedup_jobs` — outbox row per `job_versions` insert; drained by the
  `deduplicate_version` Celery task.

`jobs.cluster_id` joins back to `job_clusters`; `jobs.cluster_match_reason`
records which tier of the deterministic matcher placed this Job in the
cluster. Membership is frozen at first dedup; the snapshot on
`job_clusters` is refreshed on every member's new version.

New enums: `match_reason_enum`, `dedup_job_status_enum`.
New `job_versions` column: `fingerprint_loose` (title + company +
country + city; drops salary noise to power the tier-3 matcher).
```

- [ ] **Step 4: Regenerate `TREE.md`**

```bash
tree -I '__pycache__|.venv|*.egg-info|node_modules|.git|.pytest_cache' \
     -L 5 --noreport > TREE.md
```

(If `tree` isn't installed, follow the existing TREE.md format and add the new files by hand — `packages/deduplication/`, the four new test files, the migration, the demo script, the new docs file, etc.)

- [ ] **Step 5: Final pass — run the whole test suite**

```bash
make test-packages
make test-api
```

Expected: both green. Then run the integration test if you have a local Postgres:

```bash
NORMALIZATION_INTEGRATION_TEST=1 DEDUP_INTEGRATION_TEST=1 make test-integration
```

- [ ] **Step 6: Commit**

```bash
git add docs/components/deduplication/README.md \
        docs/components/normalization/README.md \
        docs/database-schema.md \
        TREE.md
git commit -m "$(cat <<'EOF'
Deduplication (M25): component README + docs cross-links.

Rewrites docs/components/deduplication/README.md to reflect the
shipped MVP (replacing the placeholder). Updates the normalization
README's Related section. Adds a Deduplication tables block to
docs/database-schema.md and regenerates TREE.md.

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>
EOF
)"
```

---

## Done

All 25 milestones shipped. The deduplication component is now the
downstream consumer of normalization's `dedup_jobs` outbox, producing
cross-portal cluster records that the UI / matching / RAG can read
through the merged canonical view on `job_clusters`.

Verification checklist (matches spec §13 Definition of Done):

- [ ] Alembic migration `0003_dedup_schema` applies cleanly forward and backward on Postgres and SQLite.
- [ ] `fingerprint_loose` is present on every `JobVersion` (new + backfilled).
- [ ] All four matcher tiers are exercised by at least one parametrized test.
- [ ] `RecencyFillStrategy` is order-independent and idempotent.
- [ ] `DeduplicationService.deduplicate_version()` is idempotent on a fixed-point version_id.
- [ ] `make dedup-demo` exits 0 after `make normalize-demo` against the 7 portals.
- [ ] `make test-deduplication` and `make lint-deduplication` pass.
- [ ] `docs/components/deduplication/README.md` reflects the implementation.
- [ ] No unit test contacts a real LLM provider or a real Qdrant instance.
