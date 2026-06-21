# ATS Portal Discovery & Detection Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Detect ATS (Ashby/Lever/Greenhouse) links on scraped aggregator listings, register the employer's ATS slug, skip normalizing the aggregator copy, and ingest the authoritative posting via templated per-company ATS boards.

**Architecture:** A pure ATS registry maps a posting URL → `(system, slug)`; the dedup domain denylist is derived from it. A new pre-normalization detection stage (post-scrape) resolves the company, registers its ATS slug, and marks the normalizer job `skipped` when an ATS board will own the listing. ATS systems are modeled as one templated `PortalConfig` per system (a `{site}` placeholder); discovery materializes a concrete board per registered company under a single `IngestionPortal`.

**Tech Stack:** Python 3.12, SQLAlchemy 2, Alembic, Pydantic v2, pytest, BeautifulSoup (`bs4`), `rapidfuzz` (via dedup). Source spec: `docs/superpowers/specs/2026-06-21-ats-portal-discovery-design.md`.

## Global Constraints

- **Prerequisite (M0): company-dedup Phase 1 must be implemented first** — execute `docs/superpowers/plans/2026-06-21-company-dedup.md`. This plan consumes `CompanyResolver` (`apps/api/app/services/normalization/company_resolver.py`), `Company.match_key`/`Company.domain`, `normalize_company_name` (`jobfitengine_shared.text`), and `company_identity.py` with `ATS_DOMAIN_DENYLIST`. Migration `0007_company_match_keys` is the latest revision when this plan starts.
- **No new runtime dependencies.** `bs4` is already used by the discovery/normalization code. Pure helpers are stdlib-only and must not import SQLAlchemy.
- **Package layering:** `packages/ingestion` must **not** import `packages/deduplication`. Registry-membership validation of `ats.system` therefore lives in `apps/api` (which already depends on both), not in `config.py`.
- **No lost jobs:** detection may only skip a listing when an **enabled** templated portal exists for that ATS system (`active_ats_systems`). An ATS system with no enabled portal must fall through to normal normalization.
- **ATS boards are authoritative:** detection is a no-op for a job whose own portal is an ATS template (`is_ats_portal`), or every ATS-board posting would self-skip.
- **`{site}` substitution uses `str.replace`, never `.format`** — `{external_id}`, `{page}`, `{cursor}` must survive materialization.
- **Forward-only / additive:** new nullable columns; `normalizer_jobs.status` is free-text `String(32)` so the new `skipped` value needs **no migration**; existing portals/behavior unchanged.
- Tests are deterministic, call no live LLM/HTTP, and use the SQLite in-memory `db`/`_sf()` fixtures already in the suite.
- **Commands** (run in the local Docker setup, per `AGENTS.md`): `make test-shared`, `make test-deduplication`, `make test-ingestion`, `make test-normalization`, `make test-api`, `make db-migrate`, `make lint`.

---

## File Structure

| Action | Path | Responsibility |
|---|---|---|
| Create | `packages/deduplication/src/jobfitengine_deduplication/ats_registry.py` | `AtsSystem`, `AtsHit`, `ATS_REGISTRY`, `match_ats` |
| Create | `packages/deduplication/tests/test_ats_registry.py` | Registry/`match_ats` tests |
| Modify | `packages/deduplication/src/jobfitengine_deduplication/company_identity.py` | Derive `ATS_DOMAIN_DENYLIST` from the registry |
| Modify | `packages/deduplication/tests/test_company_identity.py` | Denylist-parity test |
| Modify | `packages/ingestion/src/jobfitengine_ingestion/config.py` | `AtsTemplateConfig`, `PortalConfig.ats`, `{site}` validation, `materialize_ats_portal` |
| Modify | `packages/ingestion/src/jobfitengine_ingestion/__init__.py` | Export `materialize_ats_portal`, `AtsTemplateConfig` |
| Modify | `packages/ingestion/tests/test_config.py` | Config + materialization tests |
| Modify | `apps/api/app/models/canonical.py` | `Company.ats_portal`, `Company.ats_slug` + index |
| Create | `apps/api/alembic/versions/0008_company_ats_fields.py` | Columns + index migration |
| Create | `packages/normalization/src/jobfitengine_normalization/detection_fields.py` | Cheap non-LLM field extraction |
| Create | `packages/normalization/tests/test_detection_fields.py` | Extraction tests |
| Create | `apps/api/app/services/normalization/ats_detection.py` | `AtsDetectionService` |
| Create | `apps/api/tests/test_ats_detection.py` | Detection-decision tests |
| Modify | `apps/api/app/workers/normalization_tasks.py` | Run detection pre-pipeline; `skipped` status |
| Modify | `apps/api/app/models/ingestion.py` | Document `skipped` in `NormalizerJob` status list |
| Modify | `apps/api/tests/test_normalization_tasks.py` | Skip-path wiring tests |
| Modify | `apps/api/app/services/ingestion/discovery_run.py` | Expand ATS templates per company |
| Modify | `apps/api/tests/test_discovery_run_service.py` | ATS-expansion tests |
| Modify | `config/portals.yml` | Ashby (Task 9), Lever (Task 10), Greenhouse (Task 11) |
| Modify | `docs/components/ingestion/README.md`, `docs/components/deduplication/README.md`, `docs/future-plans.md` | Document the feature |

---

## Task 1: ATS registry (`ats_registry.py`)

**Files:**
- Create: `packages/deduplication/src/jobfitengine_deduplication/ats_registry.py`
- Test: `packages/deduplication/tests/test_ats_registry.py`

**Interfaces:**
- Produces: `match_ats(url: str | None) -> AtsHit | None`; `AtsHit(system_id: str, slug: str)`; `AtsSystem(system_id: str, host_suffixes: tuple[str, ...], extract_slug: Callable[[str], str | None])`; `ATS_REGISTRY: dict[str, AtsSystem]`

- [ ] **Step 1: Write the failing tests**

Create `packages/deduplication/tests/test_ats_registry.py`:

```python
import pytest

from jobfitengine_deduplication.ats_registry import ATS_REGISTRY, AtsHit, match_ats


@pytest.mark.parametrize("url,expected", [
    ("https://jobs.ashbyhq.com/Deel/eef5c286-e727-4a37-ad15-629022a02950/application",
     AtsHit("ashby", "Deel")),
    ("https://jobs.ashbyhq.com/OpenAI", AtsHit("ashby", "OpenAI")),
    ("https://jobs.lever.co/netflix/abc-123", AtsHit("lever", "netflix")),
    ("https://api.lever.co/v0/postings/netflix?mode=json", AtsHit("lever", "netflix")),
    ("https://boards.greenhouse.io/stripe/jobs/12345", AtsHit("greenhouse", "stripe")),
    ("https://job-boards.greenhouse.io/stripe/jobs/12345", AtsHit("greenhouse", "stripe")),
    ("https://boards.greenhouse.io/embed/job_app?for=stripe&token=99", AtsHit("greenhouse", "stripe")),
])
def test_match_ats_extracts_system_and_slug(url, expected):
    assert match_ats(url) == expected


@pytest.mark.parametrize("url", [
    None, "", "not a url", "https://acme.com/careers/123",
    "https://www.linkedin.com/jobs/view/123", "https://jobs.ashbyhq.com/",
])
def test_match_ats_returns_none_for_non_ats_or_slugless(url):
    assert match_ats(url) is None


def test_match_ats_rejects_unsafe_slug():
    # A path that yields an empty/whitespace first segment is not a slug.
    assert match_ats("https://jobs.ashbyhq.com//application") is None


def test_registry_contains_v1_systems():
    assert set(ATS_REGISTRY) == {"ashby", "lever", "greenhouse"}
```

- [ ] **Step 2: Run tests to confirm they fail**

Run: `make test-deduplication`
Expected: FAIL — `ModuleNotFoundError: jobfitengine_deduplication.ats_registry`.

- [ ] **Step 3: Implement the registry**

Create `packages/deduplication/src/jobfitengine_deduplication/ats_registry.py`:

```python
"""ATS system registry: posting-URL → (system, slug) for templatable boards.

Pure, stdlib-only. The single source of truth for which applicant-tracking
systems jobfitengine can both *detect* (extract a company slug from a posting
URL) and *scrape* via a templated portal. The deduplication domain denylist is
derived from this registry's hosts — see ``company_identity.py``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable
from urllib.parse import parse_qs, urlsplit

_SAFE_SLUG_RE = re.compile(r"^[^\s/?#{}]+$")


@dataclass(frozen=True)
class AtsSystem:
    system_id: str
    host_suffixes: tuple[str, ...]
    extract_slug: Callable[[str], str | None]


@dataclass(frozen=True)
class AtsHit:
    system_id: str
    slug: str


def _first_path_segment(url: str) -> str | None:
    seg = urlsplit(url).path.lstrip("/").split("/", 1)[0]
    return seg or None


def _lever_slug(url: str) -> str | None:
    path = urlsplit(url).path.lstrip("/")
    if path.startswith("v0/postings/"):
        path = path[len("v0/postings/"):]
    seg = path.split("/", 1)[0]
    return seg or None


def _greenhouse_slug(url: str) -> str | None:
    parts = urlsplit(url)
    if parts.path.startswith("/embed/job_app"):
        values = parse_qs(parts.query).get("for")
        return values[0] if values else None
    return _first_path_segment(url)


ATS_REGISTRY: dict[str, AtsSystem] = {
    "ashby": AtsSystem("ashby", ("ashbyhq.com",), _first_path_segment),
    "lever": AtsSystem("lever", ("lever.co",), _lever_slug),
    "greenhouse": AtsSystem("greenhouse", ("greenhouse.io",), _greenhouse_slug),
}


def match_ats(url: str | None) -> AtsHit | None:
    """Return ``AtsHit(system, slug)`` for a posting URL, else ``None``.

    Matches only registry systems (those we can template + scrape). The host
    must equal or be a subdomain of a system's host suffix; the slug comes from
    that system's ``extract_slug`` and must be URL-safe.
    """
    if not url:
        return None
    candidate = url if "//" in url else "//" + url
    host = urlsplit(candidate).hostname
    if host is None:
        return None
    host = host.lower()
    for system in ATS_REGISTRY.values():
        if not any(host == s or host.endswith("." + s) for s in system.host_suffixes):
            continue
        slug = system.extract_slug(candidate)
        if slug and _SAFE_SLUG_RE.match(slug):
            return AtsHit(system.system_id, slug)
        return None
    return None
```

- [ ] **Step 4: Run tests to confirm they pass**

Run: `make test-deduplication`
Expected: PASS (all, including the new file).

- [ ] **Step 5: Commit**

```bash
git add packages/deduplication/src/jobfitengine_deduplication/ats_registry.py \
        packages/deduplication/tests/test_ats_registry.py
git commit -m "feat(deduplication): add ATS registry with match_ats slug extraction"
```

---

## Task 2: derive the denylist from the registry

**Files:**
- Modify: `packages/deduplication/src/jobfitengine_deduplication/company_identity.py`
- Test: `packages/deduplication/tests/test_company_identity.py`

**Interfaces:**
- Consumes: `ATS_REGISTRY` (Task 1)
- Produces: `ATS_DOMAIN_DENYLIST` unchanged in type (`frozenset[str]`) and contents

- [ ] **Step 1: Write the failing test**

Append to `packages/deduplication/tests/test_company_identity.py`:

```python
from jobfitengine_deduplication.ats_registry import ATS_REGISTRY
from jobfitengine_deduplication.company_identity import ATS_DOMAIN_DENYLIST


def test_denylist_includes_every_registry_host():
    for system in ATS_REGISTRY.values():
        for host in system.host_suffixes:
            assert host in ATS_DOMAIN_DENYLIST


def test_denylist_keeps_non_templatable_ats_hosts():
    assert {"workday.com", "icims.com", "smartrecruiters.com"} <= ATS_DOMAIN_DENYLIST
```

- [ ] **Step 2: Run the test to confirm it fails (or passes trivially)**

Run: `make test-deduplication`
Expected: the new `test_denylist_includes_every_registry_host` FAILS only if the literal denylist drifts from the registry; otherwise it passes but the source still hard-codes the hosts. Proceed to refactor so the relationship is enforced in code.

- [ ] **Step 3: Refactor the denylist to derive from the registry**

In `packages/deduplication/src/jobfitengine_deduplication/company_identity.py`, replace the literal `ATS_DOMAIN_DENYLIST = frozenset({...})` block with:

```python
from jobfitengine_deduplication.ats_registry import ATS_REGISTRY

# ATS/aggregator hosts that are NOT templatable boards (no slug extraction /
# scraper yet) but must still suppress the company domain-match tier.
_EXTRA_DENYLIST_HOSTS: frozenset[str] = frozenset({
    "workable.com",
    "recruitee.com",
    "bamboohr.com",
    "smartrecruiters.com",
    "breezy.hr",
    "workday.com",
    "myworkdayjobs.com",
    "teamtailor.com",
    "personio.com",
    "jobvite.com",
    "icims.com",
})

# Templatable systems contribute their hosts via the registry so the two never
# drift; the rest are listed above.
ATS_DOMAIN_DENYLIST: frozenset[str] = _EXTRA_DENYLIST_HOSTS | frozenset(
    suffix for system in ATS_REGISTRY.values() for suffix in system.host_suffixes
)
```

(Keep `extract_domain` and `is_denylisted_domain` exactly as they are.)

- [ ] **Step 4: Run tests to confirm they pass**

Run: `make test-deduplication`
Expected: PASS — both new tests plus all pre-existing `is_denylisted_domain` tests (greenhouse.io / boards.greenhouse.io still denylisted).

- [ ] **Step 5: Commit**

```bash
git add packages/deduplication/src/jobfitengine_deduplication/company_identity.py \
        packages/deduplication/tests/test_company_identity.py
git commit -m "refactor(deduplication): derive ATS denylist from the registry"
```

---

## Task 3: portal config `ats` block + `{site}` materialization

**Files:**
- Modify: `packages/ingestion/src/jobfitengine_ingestion/config.py`
- Modify: `packages/ingestion/src/jobfitengine_ingestion/__init__.py`
- Test: `packages/ingestion/tests/test_config.py`

**Interfaces:**
- Produces: `AtsTemplateConfig(system: str)`; `PortalConfig.ats: AtsTemplateConfig | None`; `materialize_ats_portal(portal: PortalConfig, slug: str) -> PortalConfig`

- [ ] **Step 1: Write the failing tests**

Append to `packages/ingestion/tests/test_config.py` (create the file with this content if it does not exist; it imports the loader the suite already uses elsewhere):

```python
import pytest

from jobfitengine_ingestion.config import materialize_ats_portal
from jobfitengine_ingestion import load_portal_config

_ATS_YAML = """
version: 1
portals:
  - id: ashby
    name: Ashby
    base_url: https://api.ashbyhq.com
    default_driver: json_api
    ats:
      system: ashby
    discovery:
      full:
        start_urls: ["/posting-api/job-board/{site}?includeCompensation=true"]
        items_path: "jobs"
        external_id_path: "id"
        listing_url_path: "jobUrl"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "id" }
      fields: { title: "title" }
"""

_ATS_YAML_NO_SITE = _ATS_YAML.replace("{site}", "fixed-company")


def _load(tmp_path, text):
    p = tmp_path / "p.yml"
    p.write_text(text, encoding="utf-8")
    return load_portal_config(p, env={}).portals[0]


def test_ats_portal_parses(tmp_path):
    portal = _load(tmp_path, _ATS_YAML)
    assert portal.ats is not None
    assert portal.ats.system == "ashby"


def test_ats_portal_requires_site_placeholder(tmp_path):
    with pytest.raises(Exception) as exc:
        _load(tmp_path, _ATS_YAML_NO_SITE)
    assert "{site}" in str(exc.value)


def test_materialize_substitutes_site_only(tmp_path):
    portal = _load(tmp_path, _ATS_YAML)
    concrete = materialize_ats_portal(portal, "Deel")
    assert concrete.ats is None
    assert concrete.discovery.full.start_urls == [
        "/posting-api/job-board/Deel?includeCompensation=true"
    ]


def test_materialize_preserves_other_placeholders(tmp_path):
    portal = _load(tmp_path, _ATS_YAML)
    portal = portal.model_copy(update={
        "scraping": portal.scraping.model_copy(
            update={"detail_url_template": "/posting/{site}/{external_id}",
                    "input": "remote", "detail_select": None}
        )
    })
    concrete = materialize_ats_portal(portal, "Deel")
    assert concrete.scraping.detail_url_template == "/posting/Deel/{external_id}"


def test_materialize_rejects_unsafe_slug(tmp_path):
    portal = _load(tmp_path, _ATS_YAML)
    with pytest.raises(ValueError, match="unsafe"):
        materialize_ats_portal(portal, "a/b")
```

- [ ] **Step 2: Run tests to confirm they fail**

Run: `make test-ingestion`
Expected: FAIL — `extra fields not permitted` for `ats` (PortalConfig is `extra="forbid"`) and `cannot import materialize_ats_portal`.

- [ ] **Step 3: Add the `ats` field, validation, and materializer to `config.py`**

In `packages/ingestion/src/jobfitengine_ingestion/config.py`, add the model class after `RateLimit` (around line 56):

```python
class AtsTemplateConfig(_Strict):
    """Marks a portal as an ATS template expanded per registered company.

    ``system`` is the ATS system id (e.g. ``ashby``). Template fields
    (``base_url``, ``start_urls``, ``detail_url_template``, pagination
    ``url_template``) carry the literal token ``{site}``, substituted per
    company at discovery time.
    """

    system: str
```

Add the field to `PortalConfig` (after `rate_limit`, around line 347):

```python
    ats: AtsTemplateConfig | None = None
```

Add a validator to `PortalConfig` (after `_icon_filename_shape`):

```python
    @model_validator(mode="after")
    def _ats_template_has_site(self) -> "PortalConfig":
        if self.ats is None:
            return self
        candidates: list[str] = [self.base_url]
        if self.scraping.detail_url_template:
            candidates.append(self.scraping.detail_url_template)
        for stage in (self.discovery.full, self.discovery.incremental):
            if stage is None:
                continue
            candidates.extend(stage.start_urls)
            if stage.pagination and stage.pagination.url_template:
                candidates.append(stage.pagination.url_template)
        if not any("{site}" in c for c in candidates):
            raise ValueError(
                "ats portal config must contain a '{site}' placeholder in "
                "base_url, start_urls, detail_url_template, or pagination.url_template"
            )
        return self
```

Add the materializer at module end (after `load_portal_config`):

```python
_SAFE_SLUG_RE = re.compile(r"^[^\s/?#{}]+$")


def _replace_site(value: Any, slug: str) -> Any:
    if isinstance(value, str):
        return value.replace("{site}", slug)
    if isinstance(value, list):
        return [_replace_site(v, slug) for v in value]
    if isinstance(value, dict):
        return {k: _replace_site(v, slug) for k, v in value.items()}
    return value


def materialize_ats_portal(portal: PortalConfig, slug: str) -> PortalConfig:
    """Return a concrete (non-template) PortalConfig with ``{site}`` → ``slug``.

    Substitutes the literal substring ``{site}`` only (so ``{external_id}`` /
    ``{page}`` / ``{cursor}`` survive) and clears ``ats`` so the result is never
    re-expanded. Raises ``ValueError`` for a slug that is not URL-safe.
    """
    if not _SAFE_SLUG_RE.match(slug):
        raise ValueError(f"unsafe ATS slug: {slug!r}")
    data = portal.model_dump(mode="python")
    data["ats"] = None
    return PortalConfig.model_validate(_replace_site(data, slug))
```

- [ ] **Step 4: Export the new symbols**

In `packages/ingestion/src/jobfitengine_ingestion/__init__.py`, add `AtsTemplateConfig` and `materialize_ats_portal` to the imports from `.config` and to `__all__` (mirror how `PortalConfig` / `load_portal_config` are already exported).

- [ ] **Step 5: Run tests to confirm they pass**

Run: `make test-ingestion`
Expected: PASS (all, including the 5 new config tests).

- [ ] **Step 6: Commit**

```bash
git add packages/ingestion/src/jobfitengine_ingestion/config.py \
        packages/ingestion/src/jobfitengine_ingestion/__init__.py \
        packages/ingestion/tests/test_config.py
git commit -m "feat(ingestion): add ATS template portal config + {site} materialization"
```

---

## Task 4: `Company.ats_portal` / `ats_slug` columns + migration

**Files:**
- Modify: `apps/api/app/models/canonical.py` (Company class)
- Create: `apps/api/alembic/versions/0008_company_ats_fields.py`
- Test: `apps/api/tests/test_company_resolver.py` (created in M0)

**Interfaces:**
- Produces: `Company.ats_portal: str | None`, `Company.ats_slug: str | None`

- [ ] **Step 1: Write the failing test**

Append to `apps/api/tests/test_company_resolver.py`:

```python
from sqlalchemy import select as _select


def test_company_ats_fields_roundtrip(db):
    db.add(canonical.Company(
        name_canonical="deel", display_name="Deel", match_key="deel",
        ats_portal="ashby", ats_slug="Deel",
    ))
    db.flush()
    row = db.execute(
        _select(canonical.Company).where(
            canonical.Company.ats_portal == "ashby",
            canonical.Company.ats_slug == "Deel",
        )
    ).scalar_one()
    assert row.display_name == "Deel"
```

- [ ] **Step 2: Run the test to confirm it fails**

Run: `make test-api`
Expected: FAIL — `Company` has no attribute `ats_portal`.

- [ ] **Step 3: Add the columns + index to the model**

In `apps/api/app/models/canonical.py`, inside `class Company`, immediately after the `domain` column added in M0, add:

```python
    ats_portal: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ats_slug: Mapped[str | None] = mapped_column(String(255), nullable=True)
```

And after the `updated_at` column, add a `__table_args__` (Company currently has none; `Index` is already imported):

```python
    __table_args__ = (
        Index("ix_companies_ats_portal_slug", "ats_portal", "ats_slug"),
    )
```

- [ ] **Step 4: Run the test to confirm it passes**

Run: `make test-api`
Expected: PASS for `test_company_ats_fields_roundtrip` (SQLite builds the schema from the model).

- [ ] **Step 5: Write the migration**

Create `apps/api/alembic/versions/0008_company_ats_fields.py`:

```python
"""add ats_portal and ats_slug to companies

Revision ID: 0008_company_ats_fields
Revises: 0007_company_match_keys
Create Date: 2026-06-21 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008_company_ats_fields"
down_revision: Union[str, None] = "0007_company_match_keys"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("ats_portal", sa.String(length=64), nullable=True))
    op.add_column("companies", sa.Column("ats_slug", sa.String(length=255), nullable=True))
    op.create_index(
        "ix_companies_ats_portal_slug", "companies", ["ats_portal", "ats_slug"]
    )


def downgrade() -> None:
    op.drop_index("ix_companies_ats_portal_slug", table_name="companies")
    op.drop_column("companies", "ats_slug")
    op.drop_column("companies", "ats_portal")
```

- [ ] **Step 6: Verify the migration applies cleanly**

Run: `make db-migrate`
Expected: Alembic upgrades to `0008_company_ats_fields` with no error.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/models/canonical.py \
        apps/api/alembic/versions/0008_company_ats_fields.py \
        apps/api/tests/test_company_resolver.py
git commit -m "feat(api): add company ats_portal/ats_slug columns + migration"
```

---

## Task 5: cheap detection-field extraction (`detection_fields.py`)

**Files:**
- Create: `packages/normalization/src/jobfitengine_normalization/detection_fields.py`
- Test: `packages/normalization/tests/test_detection_fields.py`

**Interfaces:**
- Consumes: `FieldMappingConfig`, extractor strategy classes (existing in `jobfitengine_normalization`)
- Produces: `extract_detection_fields(*, envelope: dict, config: FieldMappingConfig) -> DetectionFields`; `DetectionFields(company_name: str | None, apply_url: str | None, description_html: str | None)`

- [ ] **Step 1: Write the failing tests**

Create `packages/normalization/tests/test_detection_fields.py`:

```python
from jobfitengine_normalization.config import FieldMappingConfig, FieldStrategy
from jobfitengine_normalization.detection_fields import (
    DetectionFields,
    extract_detection_fields,
)


def _config(fields):
    return FieldMappingConfig(fields=fields)


def test_extracts_company_apply_and_description():
    config = _config({
        "company_name": [FieldStrategy(strategy="jsonpath", path="raw.company")],
        "apply_url": [FieldStrategy(strategy="jsonpath", path="raw.link")],
        "description_html": [FieldStrategy(strategy="jsonpath", path="raw.body")],
    })
    envelope = {"raw": {"company": "Deel", "link": "https://jobs.ashbyhq.com/Deel/x",
                        "body": "<a href='x'>apply</a>"}}
    out = extract_detection_fields(envelope=envelope, config=config)
    assert out == DetectionFields(
        company_name="Deel",
        apply_url="https://jobs.ashbyhq.com/Deel/x",
        description_html="<a href='x'>apply</a>",
    )


def test_skips_llm_strategy_for_company_name():
    config = _config({
        "company_name": [FieldStrategy(strategy="llm", prompt_key="x")],
    })
    out = extract_detection_fields(envelope={"raw": {}}, config=config)
    assert out.company_name is None


def test_missing_fields_yield_none():
    out = extract_detection_fields(envelope={"raw": {}}, config=_config({}))
    assert out == DetectionFields(None, None, None)
```

(If `FieldMappingConfig`/`FieldStrategy` require additional fields, mirror their construction in `packages/normalization/tests` — check an existing pipeline test for the exact constructor shape.)

- [ ] **Step 2: Run tests to confirm they fail**

Run: `make test-normalization`
Expected: FAIL — `cannot import name 'extract_detection_fields'`.

- [ ] **Step 3: Implement the module**

Create `packages/normalization/src/jobfitengine_normalization/detection_fields.py`:

```python
"""Cheap, non-LLM extraction of the fields the ATS detection stage needs.

Runs the existing extractor strategies for ``company_name`` / ``apply_url`` /
``description_html``, skipping any ``llm`` strategy so detection never pays for
a model call before deciding whether to skip normalization entirely. Pure and
SQLAlchemy-free, matching the package boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import FieldMappingConfig
from .extractors import ExtractorContext, ExtractorStrategy
from .extractors.css_selector import CssSelectorExtractor
from .extractors.html_to_text import HtmlToTextExtractor
from .extractors.jsonpath import JsonPathExtractor
from .extractors.literal import LiteralExtractor
from .extractors.regex import RegexExtractor

_DETECTION_FIELDS = ("company_name", "apply_url", "description_html")

_NON_LLM: dict[str, ExtractorStrategy] = {
    "jsonpath": JsonPathExtractor(),
    "regex": RegexExtractor(),
    "css_selector": CssSelectorExtractor(),
    "literal": LiteralExtractor(),
    "html_to_text": HtmlToTextExtractor(),
}


@dataclass(frozen=True)
class DetectionFields:
    company_name: str | None
    apply_url: str | None
    description_html: str | None


def extract_detection_fields(
    *, envelope: dict[str, Any], config: FieldMappingConfig
) -> DetectionFields:
    raw = envelope.get("raw") or {}
    ctx = ExtractorContext(raw=raw, envelope=envelope, extracted={})
    values: dict[str, str | None] = {
        field: _first_non_llm(field, config, ctx) for field in _DETECTION_FIELDS
    }
    return DetectionFields(
        company_name=values["company_name"],
        apply_url=values["apply_url"],
        description_html=values["description_html"],
    )


def _first_non_llm(
    field: str, config: FieldMappingConfig, ctx: ExtractorContext
) -> str | None:
    for spec in config.fields.get(field, []):
        extractor = _NON_LLM.get(spec.strategy)
        if extractor is None:
            continue
        res = extractor.extract(spec, ctx)
        if res.found and res.raw_value not in (None, ""):
            return res.raw_value
    return None
```

- [ ] **Step 4: Run tests to confirm they pass**

Run: `make test-normalization`
Expected: PASS (all, including the 3 new tests).

- [ ] **Step 5: Commit**

```bash
git add packages/normalization/src/jobfitengine_normalization/detection_fields.py \
        packages/normalization/tests/test_detection_fields.py
git commit -m "feat(normalization): add cheap non-LLM detection-field extraction"
```

---

## Task 6: `AtsDetectionService`

**Files:**
- Create: `apps/api/app/services/normalization/ats_detection.py`
- Test: `apps/api/tests/test_ats_detection.py`

**Interfaces:**
- Consumes: `CompanyResolver` (M0); `Company.match_key`/`ats_portal`/`ats_slug`; `normalize_company_name` (M0); `match_ats`/`AtsHit` (Task 1); `extract_detection_fields`/`DetectionFields` (Task 5)
- Produces: `AtsDetectionService(session).detect(*, is_ats_portal: bool, active_ats_systems: set[str], envelope: dict, config: FieldMappingConfig, canonical_url: str) -> AtsDetectionResult`; `AtsDetectionResult(skipped: bool, reason: str | None, company_id: uuid.UUID | None, ats_system: str | None, ats_slug: str | None)`

- [ ] **Step 1: Write the failing tests**

Create `apps/api/tests/test_ats_detection.py`:

```python
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import canonical
from app.services.normalization.ats_detection import AtsDetectionService
from jobfitengine_normalization.config import FieldMappingConfig, FieldStrategy

_ACTIVE = {"ashby"}


def _config(**fields):
    return FieldMappingConfig(fields={
        k: [FieldStrategy(strategy="jsonpath", path=v)] for k, v in fields.items()
    })


def _envelope(canonical_url="https://wwr.com/jobs/x", **raw):
    return {"canonical_url": canonical_url, "raw": raw}


def _detect(db, *, is_ats_portal=False, active=_ACTIVE, envelope, config,
            canonical_url="https://wwr.com/jobs/x"):
    return AtsDetectionService(db).detect(
        is_ats_portal=is_ats_portal, active_ats_systems=active,
        envelope=envelope, config=config, canonical_url=canonical_url,
    )


def test_ats_portal_never_skips(db: Session):
    res = _detect(db, is_ats_portal=True,
                  envelope=_envelope(company="Deel",
                                     apply="https://jobs.ashbyhq.com/Deel/x"),
                  config=_config(company_name="raw.company", apply_url="raw.apply"))
    assert res.skipped is False


def test_apply_url_hit_registers_company_and_skips(db: Session):
    res = _detect(db,
                  envelope=_envelope(company="Deel",
                                     apply="https://jobs.ashbyhq.com/Deel/abc"),
                  config=_config(company_name="raw.company", apply_url="raw.apply"))
    assert res.skipped is True
    assert (res.ats_system, res.ats_slug) == ("ashby", "Deel")
    company = db.get(canonical.Company, res.company_id)
    assert (company.ats_portal, company.ats_slug) == ("ashby", "Deel")


def test_company_already_on_ats_skips_without_link(db: Session):
    db.add(canonical.Company(name_canonical="deel", display_name="Deel",
                             match_key="deel", ats_portal="ashby", ats_slug="Deel"))
    db.flush()
    res = _detect(db, envelope=_envelope(company="Deel"),
                  config=_config(company_name="raw.company"))
    assert res.skipped is True and res.reason == "company already on ATS"


def test_canonical_url_hit_skips(db: Session):
    res = _detect(db, canonical_url="https://jobs.ashbyhq.com/Globex/77",
                  envelope=_envelope(canonical_url="https://jobs.ashbyhq.com/Globex/77",
                                     company="Globex"),
                  config=_config(company_name="raw.company"))
    assert res.skipped is True
    assert (res.ats_system, res.ats_slug) == ("ashby", "Globex")


def test_description_scan_hit_skips(db: Session):
    body = "<p>Apply <a href='https://jobs.ashbyhq.com/Acme/9'>here</a></p>"
    res = _detect(db,
                  envelope=_envelope(company="Acme", body=body),
                  config=_config(company_name="raw.company", description_html="raw.body"))
    assert res.skipped is True
    assert (res.ats_system, res.ats_slug) == ("ashby", "Acme")


def test_inactive_system_does_not_skip(db: Session):
    res = _detect(db, active=set(),
                  envelope=_envelope(company="Deel",
                                     apply="https://jobs.ashbyhq.com/Deel/abc"),
                  config=_config(company_name="raw.company", apply_url="raw.apply"))
    assert res.skipped is False


def test_no_ats_continues_and_creates_no_company(db: Session):
    res = _detect(db, envelope=_envelope(company="Plain Co",
                                         apply="https://plainco.com/apply"),
                  config=_config(company_name="raw.company", apply_url="raw.apply"))
    assert res.skipped is False
    count = db.execute(select(func.count()).select_from(canonical.Company)).scalar_one()
    assert count == 0  # continue path leaves company creation to persist
```

- [ ] **Step 2: Run tests to confirm they fail**

Run: `make test-api`
Expected: FAIL — `cannot import name 'AtsDetectionService'`.

- [ ] **Step 3: Implement the service**

Create `apps/api/app/services/normalization/ats_detection.py`:

```python
"""ATS detection: post-scrape, pre-normalization skip decision.

Decides whether a scraped aggregator listing should be skipped because its
employer is ingested via a templated ATS board. Flush-only — the caller owns
the transaction. See docs/superpowers/specs/2026-06-21-ats-portal-discovery-design.md.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import canonical
from app.services.normalization.company_resolver import CompanyResolver
from jobfitengine_deduplication.ats_registry import AtsHit, match_ats
from jobfitengine_normalization.config import FieldMappingConfig
from jobfitengine_normalization.detection_fields import (
    DetectionFields,
    extract_detection_fields,
)
from jobfitengine_shared.text import normalize_company_name


@dataclass(frozen=True)
class AtsDetectionResult:
    skipped: bool
    reason: str | None = None
    company_id: uuid.UUID | None = None
    ats_system: str | None = None
    ats_slug: str | None = None


_CONTINUE = AtsDetectionResult(skipped=False)


class AtsDetectionService:
    """Stateless; query/flush-only. The caller commits or rolls back."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def detect(
        self, *, is_ats_portal: bool, active_ats_systems: set[str],
        envelope: dict[str, Any], config: FieldMappingConfig, canonical_url: str,
    ) -> AtsDetectionResult:
        if is_ats_portal:
            return _CONTINUE  # ATS boards are authoritative; never self-skip

        fields = extract_detection_fields(envelope=envelope, config=config)
        company = self._lookup(fields.company_name)
        if company is not None and company.ats_portal in active_ats_systems:
            return AtsDetectionResult(
                skipped=True, reason="company already on ATS", company_id=company.id,
                ats_system=company.ats_portal, ats_slug=company.ats_slug,
            )

        hit = self._find_ats(fields, canonical_url, active_ats_systems)
        if hit is None:
            return _CONTINUE  # continue path creates no company (persist does)

        company = CompanyResolver(self._s).resolve(name=fields.company_name or hit.slug)
        if company.ats_portal is None:
            company.ats_portal = hit.system_id
            company.ats_slug = hit.slug
            self._s.flush()
        return AtsDetectionResult(
            skipped=True, reason="ATS link detected", company_id=company.id,
            ats_system=hit.system_id, ats_slug=hit.slug,
        )

    def _lookup(self, name: str | None) -> canonical.Company | None:
        """Non-creating company lookup by the deterministic match_key."""
        if not name:
            return None
        match_key = normalize_company_name(name)
        return self._s.execute(
            select(canonical.Company).where(canonical.Company.match_key == match_key)
        ).scalars().first()

    def _find_ats(
        self, fields: DetectionFields, canonical_url: str, active: set[str]
    ) -> AtsHit | None:
        for url in (fields.apply_url, canonical_url):
            hit = match_ats(url)
            if hit is not None and hit.system_id in active:
                return hit
        if fields.description_html:
            return self._scan_html(fields.description_html, active)
        return None

    @staticmethod
    def _scan_html(html: str, active: set[str]) -> AtsHit | None:
        soup = BeautifulSoup(html, "html.parser")
        for anchor in soup.find_all("a", href=True):
            hit = match_ats(anchor["href"])
            if hit is not None and hit.system_id in active:
                return hit
        return None
```

- [ ] **Step 4: Run tests to confirm they pass**

Run: `make test-api`
Expected: PASS (all 7 detection tests + no regressions).

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/normalization/ats_detection.py \
        apps/api/tests/test_ats_detection.py
git commit -m "feat(normalization): add AtsDetectionService skip-decision logic"
```

---

## Task 7: wire detection into the normalizer + `skipped` status

**Files:**
- Modify: `apps/api/app/workers/normalization_tasks.py` (`normalize_listing_callable`)
- Modify: `apps/api/app/models/ingestion.py` (`NormalizerJob` status docstring)
- Test: `apps/api/tests/test_normalization_tasks.py`

**Interfaces:**
- Consumes: `AtsDetectionService` (Task 6), `load_portal_config` (`jobfitengine_ingestion`), `PortalConfig.ats` (Task 3)

- [ ] **Step 1: Write the failing test**

Append to `apps/api/tests/test_normalization_tasks.py` (mirror the module's existing setup for `normalize_listing_callable`; the helper names below assume the patterns already used there — adjust imports to match the file):

```python
def test_skips_when_apply_url_is_ats(monkeypatch, tmp_path):
    """A listing whose apply_url is an active ATS board is marked skipped."""
    from app.services.normalization.ats_detection import AtsDetectionResult
    import app.workers.normalization_tasks as nt

    monkeypatch.setattr(
        nt.AtsDetectionService, "detect",
        lambda self, **kw: AtsDetectionResult(
            skipped=True, reason="ATS link detected", ats_system="ashby", ats_slug="Deel"),
    )
    # Build a NormalizerJob + snapshot + portal as the existing tests in this
    # module do, then run:
    job_id = _make_normalizer_job(...)  # reuse this module's existing helper
    nt.normalize_listing_callable(normalizer_job_id=str(job_id),
                                  session_factory=..., artifact_store=...,
                                  config_path=...)
    with ...session() as s:
        job = s.get(ing.NormalizerJob, job_id)
        assert job.status == "skipped"
        assert s.scalar(select(func.count()).select_from(canonical.JobVersion)) == 0
```

If this module has no reusable job-setup helper, extract one from an existing
test in the file first (a refactor commit), then write this test against it.

- [ ] **Step 2: Run the test to confirm it fails**

Run: `make test-api`
Expected: FAIL — the job completes/normalizes instead of being marked `skipped`.

- [ ] **Step 3: Wire detection into `normalize_listing_callable`**

In `apps/api/app/workers/normalization_tasks.py`:

Add imports near the others:

```python
from app.services.normalization.ats_detection import AtsDetectionService
from jobfitengine_ingestion import load_portal_config
```

Inside the `try:` block, after `envelope = raw_result.model_dump(mode="json")` and **before** `nv = _run_normalization_pipeline(...)`, insert:

```python
            portal_doc = load_portal_config(config_path)
            portal_cfg = portal_doc.find(portal.portal_id)
            active_ats = {
                p.ats.system for p in portal_doc.enabled_portals() if p.ats is not None
            }
            detection = AtsDetectionService(s).detect(
                is_ats_portal=portal_cfg.ats is not None,
                active_ats_systems=active_ats,
                envelope=envelope,
                config=configs[portal.portal_id],
                canonical_url=envelope.get("canonical_url", ""),
            )
            if detection.skipped:
                norm_job.status = "skipped"
                norm_job.completed_at = datetime.now(tz=timezone.utc)
                s.commit()
                task_log.info(
                    "normalization skipped (ATS detected)",
                    normalizer_job_id=str(job_uid), reason=detection.reason,
                    ats_system=detection.ats_system, ats_slug=detection.ats_slug,
                )
                return
```

(`configs` is already loaded just above via `load_normalization_configs`; the `portal.portal_id not in configs` guard still runs first. The `return` lands before the dedup-enqueue block, so a skipped job enqueues no `DedupJob`.)

- [ ] **Step 4: Document the new status**

In `apps/api/app/models/ingestion.py`, update the `NormalizerJob.status` inline comment from `# queued|in_progress|completed|failed` to `# queued|in_progress|completed|failed|skipped` and add a one-line note to the class docstring that `skipped` means an ATS board owns the listing.

- [ ] **Step 5: Run tests to confirm they pass**

Run: `make test-api`
Expected: PASS — the skip test plus all existing normalization-task tests (non-ATS portals still normalize; `active_ats` is empty until an ATS portal is added, so existing fixtures are unaffected).

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/workers/normalization_tasks.py \
        apps/api/app/models/ingestion.py \
        apps/api/tests/test_normalization_tasks.py
git commit -m "feat(normalization): run ATS detection before pipeline; add skipped status"
```

---

## Task 8: discovery expansion for ATS templates

**Files:**
- Modify: `apps/api/app/services/ingestion/discovery_run.py`
- Test: `apps/api/tests/test_discovery_run_service.py`

**Interfaces:**
- Consumes: `materialize_ats_portal` (Task 3), `PortalConfig.ats` (Task 3), `Company.ats_portal`/`ats_slug` (Task 4)

- [ ] **Step 1: Write the failing test**

Append to `apps/api/tests/test_discovery_run_service.py`:

```python
from app.models import canonical

_ATS_FEED_YAML = """
version: 1
portals:
  - id: ashby
    name: Ashby
    base_url: https://api.ashbyhq.com
    default_driver: json_api
    ats:
      system: ashby
    discovery:
      full:
        start_urls: ["/posting-api/job-board/{site}"]
        items_path: "jobs"
        external_id_path: "id"
        listing_url_path: "url"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "id" }
      fields: { title: "title" }
"""


def test_ats_discovery_expands_per_registered_company(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _ATS_FEED_YAML)
    with sf() as s:
        s.add_all([
            canonical.Company(name_canonical="acme", display_name="Acme",
                              match_key="acme", ats_portal="ashby", ats_slug="acme"),
            canonical.Company(name_canonical="globex", display_name="Globex",
                              match_key="globex", ats_portal="ashby", ats_slug="globex"),
        ])
        s.commit()
    http = FakeHttpClient()
    http.register_json("https://api.ashbyhq.com/posting-api/job-board/acme",
                       {"jobs": [{"id": "a1", "url": "https://x/a1", "title": "A1"}]})
    http.register_json("https://api.ashbyhq.com/posting-api/job-board/globex",
                       {"jobs": [{"id": "g1", "url": "https://x/g1", "title": "G1"}]})
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2
    with sf() as s:
        jobs = s.scalars(select(ScrapeJob)).all()
        assert len(jobs) == 2
        portal_uids = {j.portal_uid for j in jobs}
        assert len(portal_uids) == 1  # all under the single ashby IngestionPortal


def test_ats_discovery_with_no_companies_is_empty_completed_run(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _ATS_FEED_YAML)
    http = FakeHttpClient()
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.discovered == 0 and summary.enqueued == 0
    with sf() as s:
        assert s.scalar(select(IngestionRun)).status == "completed"
```

- [ ] **Step 2: Run tests to confirm they fail**

Run: `make test-api`
Expected: FAIL — the ATS portal is run as a single non-template board (`{site}` unsubstituted → no matching fake response; 0 enqueued).

- [ ] **Step 3: Refactor `run_for_portal` and add the ATS branch**

In `apps/api/app/services/ingestion/discovery_run.py`:

Add imports:

```python
from jobfitengine_ingestion import materialize_ats_portal
from app.models.canonical import Company
```

Replace the body of `run_for_portal` (lines ~65-106) with a version that opens the run, then branches to a per-company loop or the single-board path, and finalizes once:

```python
    def run_for_portal(self, portal: PortalConfig, *, mode: str) -> DiscoverySummary:
        now = self._clock()
        with self._sf() as session:
            portal_row = P.upsert_portal(session, portal, now=now)
            run = IngestionRun(portal_uid=portal_row.id, mode=mode, status="running",
                               started_at=now)
            session.add(run)
            session.commit()
            run_id, portal_uid = run.id, portal_row.id

        log = get_logger("ingestion", portal.id)
        log.info("discovery run started", portal_id=portal.id, mode=mode, run_id=str(run_id))
        try:
            if portal.ats is not None:
                discovered, enqueued = self._discover_ats(portal, portal_uid, run_id, mode)
            else:
                discovered, enqueued = self._discover_one(portal, portal_uid, run_id, mode)
            with self._sf() as session:
                run_row = session.get(IngestionRun, run_id)
                assert run_row is not None
                run_row.status = "completed"
                run_row.completed_at = self._clock()
                run_row.listings_discovered = discovered
                run_row.listings_enqueued = enqueued
                session.commit()
            log.info("discovery run completed", portal_id=portal.id, mode=mode,
                     run_id=str(run_id), discovered=discovered, enqueued=enqueued)
        except Exception as exc:  # noqa: BLE001 - boundary: record + reraise
            log.error("discovery run failed", portal_id=portal.id, mode=mode,
                      run_id=str(run_id), exc=exc)
            self._fail_run(run_id, str(exc))
            raise

        return DiscoverySummary(run_id=run_id, portal_id=portal.id, mode=mode,
                                discovered=discovered, enqueued=enqueued)

    def _discover_one(
        self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID, mode: str,
    ) -> tuple[int, int]:
        http = self._policy_factory(portal, self._http)
        discovery = DiscoveryService(http, clock=self._clock)
        if mode == "full":
            disco = discovery.run_full(portal)
        else:
            seen = self._seen_external_ids(portal_uid)
            disco = discovery.run_incremental(portal, seen_external_ids=seen)
        enqueued = self._enqueue(portal, portal_uid, run_id, disco.listings,
                                 discovery.fetch_cache)
        return len(disco.listings), enqueued

    def _discover_ats(
        self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID, mode: str,
    ) -> tuple[int, int]:
        log = get_logger("ingestion", portal.id)
        total_discovered = total_enqueued = 0
        for slug in self._ats_slugs(portal.ats.system):
            concrete = materialize_ats_portal(portal, slug)
            discovered, enqueued = self._discover_one(concrete, portal_uid, run_id, mode)
            total_discovered += discovered
            total_enqueued += enqueued
            log.info("ats company discovered", portal_id=portal.id, ats_slug=slug,
                     discovered=discovered, enqueued=enqueued)
        return total_discovered, total_enqueued

    def _ats_slugs(self, system: str) -> list[str]:
        with self._sf() as session:
            return list(session.scalars(
                select(Company.ats_slug)
                .where(Company.ats_portal == system, Company.ats_slug.is_not(None))
                .distinct()
            ))
```

(The pre-existing `_enqueue`, `_job_input_plan`, `_seen_external_ids`, `_fail_run` are unchanged. `select` and `uuid` are already imported.)

- [ ] **Step 4: Run tests to confirm they pass**

Run: `make test-api`
Expected: PASS — both new ATS tests plus all pre-existing discovery tests (non-ATS path unchanged).

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/ingestion/discovery_run.py \
        apps/api/tests/test_discovery_run_service.py
git commit -m "feat(ingestion): expand ATS template portals per registered company"
```

---

## Task 9: Ashby templated portal + end-to-end (vertical slice)

**Files:**
- Modify: `config/portals.yml` (add the `ashby` ATS portal)
- Test: `apps/api/tests/test_ats_detection.py` (a registry-membership guard test) and a portal-config load assertion

**Interfaces:** none new — exercises Tasks 1-8 together.

- [ ] **Step 1: Add the Ashby portal to `config/portals.yml`**

Model the field paths on the existing Ashby fixture
(`packages/ingestion/tests/test_pipeline_ashby_fixture.py`) so discovery,
scraping, and normalization agree with the real Ashby job-board JSON. Append:

```yaml
  - id: ashby
    name: Ashby
    enabled: true
    ats:
      system: ashby
    base_url: https://api.ashbyhq.com
    default_driver: json_api
    request:
      user_agent: "jobfitengine-ingestion/0.1 (+https://jobfitengine.com)"
    rate_limit:
      requests_per_minute: 120
      concurrency: 1
    discovery:
      full:
        start_urls:
          - "/posting-api/job-board/{site}?includeCompensation=true"
        items_path: "jobs"
        external_id_path: "id"
        listing_url_path: "jobUrl"
        posted_at_path: "publishedAt"
      incremental:
        start_urls:
          - "/posting-api/job-board/{site}?includeCompensation=true"
        items_path: "jobs"
        external_id_path: "id"
        listing_url_path: "jobUrl"
        interval_minutes: 720
    scraping:
      driver: json_api
      input: feed_split
      detail_select:
        items_path: "jobs"
        id_path: "id"
      fields:
        title: "title"
        company: "{site}"
        description_html: "descriptionHtml"
        apply_url: "applyUrl"
        hosted_url: "jobUrl"
        location: "location"
        employment_type: "employmentType"
        posted_at: "publishedAt"
        salary_ashby: "compensation"
        source: { literal: "ashbyhq.com" }
    normalization:
      fields:
        title:
          - strategy: jsonpath
            path: raw.title
        company_name:
          - strategy: jsonpath
            path: raw.company
        description_html:
          - strategy: jsonpath
            path: raw.description_html
        description_plain:
          - strategy: html_to_text
            path: raw.description_html
        apply_url:
          - strategy: jsonpath
            path: raw.apply_url
        posted_at:
          - strategy: jsonpath
            path: raw.posted_at
        primary_location:
          - strategy: jsonpath
            path: raw.location
        employment_type:
          - strategy: llm
            prompt_key: normalization/employment_type
        remote_policy:
          - strategy: llm
            prompt_key: normalization/remote_policy
        seniority:
          - strategy: llm
            prompt_key: normalization/seniority
        skills_raw:
          - strategy: llm
            prompt_key: normalization/skills_raw
```

> **Note:** `company: "{site}"` makes the company name the materialized slug
> (Ashby's board JSON has no employer-name field — every job is that company).
> Verify the exact Ashby field names (`descriptionHtml`, `applyUrl`, `jobUrl`,
> `compensation`, `publishedAt`) against the fixture before finalizing; adjust
> paths to match what the fixture proves.

- [ ] **Step 2: Add a config-load assertion + registry-membership guard test**

Append to `apps/api/tests/test_ats_detection.py`:

```python
def test_real_ashby_portal_is_a_known_registry_system():
    from app.core.config import settings
    from jobfitengine_deduplication.ats_registry import ATS_REGISTRY
    from jobfitengine_ingestion import load_portal_config

    doc = load_portal_config(settings.portals_config_path)
    ats_portals = [p for p in doc.portals if p.ats is not None]
    assert any(p.id == "ashby" for p in ats_portals)
    for p in ats_portals:
        assert p.ats.system in ATS_REGISTRY, (
            f"portal {p.id!r} declares unknown ats.system {p.ats.system!r}"
        )
```

This is the registry-membership validation kept out of `config.py` for layering
reasons (Global Constraints): it lives where both packages are importable.

- [ ] **Step 3: Run the config load + full suite**

Run: `make test-api`
Expected: PASS — the new guard test confirms `portals.yml` loads and every ATS
portal's `system` is a registry id.

- [ ] **Step 4: Manual end-to-end check (documented, not a unit test)**

Document in the PR description the manual sequence to validate the slice:
1. Run an aggregator discovery+scrape whose listing's `apply_url` is an Ashby
   board (e.g. a WeWorkRemotely job linking to `jobs.ashbyhq.com/<slug>`).
2. Confirm the normalizer job is `skipped` and the company row has
   `ats_portal="ashby"`, `ats_slug="<slug>"`.
3. Trigger an `ashby` discovery run; confirm that company's board is scraped and
   its jobs normalize (status `completed`) and get a `DedupJob`.

- [ ] **Step 5: Commit**

```bash
git add config/portals.yml apps/api/tests/test_ats_detection.py
git commit -m "feat(ingestion): add Ashby templated ATS portal (vertical slice)"
```

---

## Task 10: Lever templated portal

**Files:**
- Modify: `config/portals.yml` (add the `lever` ATS portal)
- Test: `apps/api/tests/test_ats_detection.py`

**Interfaces:** none new — Lever is already in `ATS_REGISTRY` (Task 1).

- [ ] **Step 1: Add the Lever portal to `config/portals.yml`**

Lever's public API returns the full board in one response (UUID ids → no
namespacing). Append:

```yaml
  - id: lever
    name: Lever
    enabled: true
    ats:
      system: lever
    base_url: https://api.lever.co
    default_driver: json_api
    request:
      user_agent: "jobfitengine-ingestion/0.1 (+https://jobfitengine.com)"
    rate_limit:
      requests_per_minute: 120
      concurrency: 1
    discovery:
      full:
        start_urls: ["/v0/postings/{site}?mode=json"]
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "hostedUrl"
        posted_at_path: "createdAt"
      incremental:
        start_urls: ["/v0/postings/{site}?mode=json"]
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "hostedUrl"
        interval_minutes: 720
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "$", id_path: "id" }
      fields:
        title: "text"
        company: "{site}"
        description_html: "descriptionPlain"
        apply_url: "applyUrl"
        hosted_url: "hostedUrl"
        location: "categories.location"
        employment_type: "categories.commitment"
        posted_at: "createdAt"
        source: { literal: "lever.co" }
    normalization:
      fields:
        title:
          - strategy: jsonpath
            path: raw.title
        company_name:
          - strategy: jsonpath
            path: raw.company
        description_html:
          - strategy: jsonpath
            path: raw.description_html
        description_plain:
          - strategy: html_to_text
            path: raw.description_html
        apply_url:
          - strategy: jsonpath
            path: raw.apply_url
        posted_at:
          - strategy: jsonpath
            path: raw.posted_at
        primary_location:
          - strategy: jsonpath
            path: raw.location
        employment_type:
          - strategy: llm
            prompt_key: normalization/employment_type
        remote_policy:
          - strategy: llm
            prompt_key: normalization/remote_policy
        seniority:
          - strategy: llm
            prompt_key: normalization/seniority
        skills_raw:
          - strategy: llm
            prompt_key: normalization/skills_raw
```

Verify Lever field names against `packages/ingestion/tests/test_pipeline_lever_fixture.py` and adjust paths to match.

- [ ] **Step 2: Extend the registry-membership test for Lever**

In `apps/api/tests/test_ats_detection.py`, update the guard test to also assert a
`lever` portal exists:

```python
    assert any(p.id == "lever" for p in ats_portals)
```

- [ ] **Step 3: Run the suite**

Run: `make test-api`
Expected: PASS — config loads; `lever` resolves to a registry system.

- [ ] **Step 4: Commit**

```bash
git add config/portals.yml apps/api/tests/test_ats_detection.py
git commit -m "feat(ingestion): add Lever templated ATS portal"
```

---

## Task 11: Greenhouse portal + external_id namespacing

**Files:**
- Modify: `apps/api/app/services/ingestion/discovery_run.py` (namespace refs per slug)
- Modify: `config/portals.yml` (add the `greenhouse` ATS portal)
- Test: `apps/api/tests/test_discovery_run_service.py`

**Interfaces:**
- Produces: `_namespace_external_id(system: str, slug: str, external_id: str) -> str` (a `DiscoveryRunService` static helper)

Greenhouse uses per-board numeric ids that collide across companies under one
`portal_uid`. Namespacing makes refs unique without affecting feed-part
selection (which still matches the raw id inside the feed bytes).

- [ ] **Step 1: Write the failing test**

Append to `apps/api/tests/test_discovery_run_service.py`:

```python
_GH_YAML = """
version: 1
portals:
  - id: greenhouse
    name: Greenhouse
    base_url: https://boards-api.greenhouse.io
    default_driver: json_api
    ats:
      system: greenhouse
    discovery:
      full:
        start_urls: ["/v1/boards/{site}/jobs"]
        items_path: "jobs"
        external_id_path: "id"
        listing_url_path: "absolute_url"
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "id" }
      fields: { title: "title" }
"""


def test_greenhouse_namespaces_colliding_external_ids(tmp_path):
    sf = _sf()
    when = datetime(2026, 5, 30, tzinfo=timezone.utc)
    portal = _portal(tmp_path, _GH_YAML)
    with sf() as s:
        s.add_all([
            canonical.Company(name_canonical="acme", display_name="Acme",
                              match_key="acme", ats_portal="greenhouse", ats_slug="acme"),
            canonical.Company(name_canonical="globex", display_name="Globex",
                              match_key="globex", ats_portal="greenhouse", ats_slug="globex"),
        ])
        s.commit()
    http = FakeHttpClient()
    # Same numeric id 100 on both boards — would collide without namespacing.
    http.register_json("https://boards-api.greenhouse.io/v1/boards/acme/jobs",
                       {"jobs": [{"id": 100, "absolute_url": "https://x/acme/100", "title": "A"}]})
    http.register_json("https://boards-api.greenhouse.io/v1/boards/globex/jobs",
                       {"jobs": [{"id": 100, "absolute_url": "https://x/globex/100", "title": "G"}]})
    spool = FilesystemSpoolStore(tmp_path / "spool")
    summary = _service(sf, spool, http, when).run_for_portal(portal, mode="full")
    assert summary.enqueued == 2  # both kept; ids namespaced by slug
    with sf() as s:
        refs = s.scalars(select(SourceListingRef.external_id)).all()
        assert set(refs) == {"acme:100", "globex:100"}
```

(Import `SourceListingRef` at the top of the test module if not already present.)

- [ ] **Step 2: Run the test to confirm it fails**

Run: `make test-api`
Expected: FAIL — the second board's `id=100` collides on
`uq_source_listing_refs_portal_external` (only one ref/enqueue).

- [ ] **Step 3: Add slug-namespacing for namespaced systems**

In `apps/api/app/services/ingestion/discovery_run.py`, add a static helper and
apply it in `_discover_ats` before enqueue. Systems whose ids are globally
unique (ashby, lever) are left untouched:

```python
_NAMESPACED_ATS_SYSTEMS = frozenset({"greenhouse"})
```

```python
    @staticmethod
    def _namespace_external_id(system: str, slug: str, external_id: str) -> str:
        if system in _NAMESPACED_ATS_SYSTEMS:
            return f"{slug}:{external_id}"
        return external_id
```

In `_discover_ats`, after `concrete = materialize_ats_portal(portal, slug)`,
rewrite each discovered listing's `external_id` (and keep the raw id for feed
selection). Replace the loop body with a per-slug discovery that namespaces refs
at enqueue time:

```python
        for slug in self._ats_slugs(portal.ats.system):
            concrete = materialize_ats_portal(portal, slug)
            http = self._policy_factory(concrete, self._http)
            discovery = DiscoveryService(http, clock=self._clock)
            if mode == "full":
                disco = discovery.run_full(concrete)
            else:
                seen = self._seen_external_ids(portal_uid)
                disco = discovery.run_incremental(concrete, seen_external_ids=seen)
            listings = [
                self._with_namespaced_id(listing, portal.ats.system, slug)
                for listing in disco.listings
            ]
            enqueued = self._enqueue(concrete, portal_uid, run_id, listings,
                                     discovery.fetch_cache)
            total_discovered += len(listings)
            total_enqueued += enqueued
            log.info("ats company discovered", portal_id=portal.id, ats_slug=slug,
                     discovered=len(listings), enqueued=enqueued)
```

Add the listing rewriter (uses `DiscoveredListing.model_copy`; the contract is a
Pydantic model — confirm and use `dataclasses.replace` if it is a dataclass):

```python
    def _with_namespaced_id(self, listing, system: str, slug: str):
        new_id = self._namespace_external_id(system, slug, listing.external_id)
        if new_id == listing.external_id:
            return listing
        return listing.model_copy(update={"external_id": new_id})
```

> **Feed-split caveat:** for `feed_split`, `select_part(portal, feed_bytes,
> external_id)` matches the **raw** id inside the feed. Namespacing must happen
> only on the ref/job identity, not on the value passed to `select_part`.
> Because `_job_input_plan` calls `select_part(portal, feed_bytes,
> listing.external_id)`, pass the **raw** id to part selection. Implement by
> namespacing at the `upsert_listing_ref` boundary inside `_enqueue` for ATS
> runs, OR keep the raw id on the listing and namespace only the ref's
> `external_id`/job `input_ref`. Choose the boundary that keeps `select_part`
> receiving the raw id, and add an assertion in the test that the spooled part
> for `globex:100` contains the raw `"id": 100` (or `"id":100`).

(If `_discover_one` no longer has a non-ATS caller after this change, keep it for
the non-ATS branch of `run_for_portal` — only `_discover_ats` is rewritten.)

- [ ] **Step 4: Add the Greenhouse portal to `config/portals.yml`**

```yaml
  - id: greenhouse
    name: Greenhouse
    enabled: true
    ats:
      system: greenhouse
    base_url: https://boards-api.greenhouse.io
    default_driver: json_api
    request:
      user_agent: "jobfitengine-ingestion/0.1 (+https://jobfitengine.com)"
    rate_limit:
      requests_per_minute: 120
      concurrency: 1
    discovery:
      full:
        start_urls: ["/v1/boards/{site}/jobs?content=true"]
        items_path: "jobs"
        external_id_path: "id"
        listing_url_path: "absolute_url"
        posted_at_path: "updated_at"
      incremental:
        start_urls: ["/v1/boards/{site}/jobs?content=true"]
        items_path: "jobs"
        external_id_path: "id"
        listing_url_path: "absolute_url"
        interval_minutes: 720
    scraping:
      driver: json_api
      input: feed_split
      detail_select: { items_path: "jobs", id_path: "id" }
      fields:
        title: "title"
        company: "{site}"
        description_html: "content"
        apply_url: "absolute_url"
        hosted_url: "absolute_url"
        location: "location.name"
        posted_at: "updated_at"
        source: { literal: "greenhouse.io" }
    normalization:
      fields:
        title:
          - strategy: jsonpath
            path: raw.title
        company_name:
          - strategy: jsonpath
            path: raw.company
        description_html:
          - strategy: jsonpath
            path: raw.description_html
        description_plain:
          - strategy: html_to_text
            path: raw.description_html
        apply_url:
          - strategy: jsonpath
            path: raw.apply_url
        posted_at:
          - strategy: jsonpath
            path: raw.posted_at
        primary_location:
          - strategy: jsonpath
            path: raw.location
        employment_type:
          - strategy: llm
            prompt_key: normalization/employment_type
        remote_policy:
          - strategy: llm
            prompt_key: normalization/remote_policy
        seniority:
          - strategy: llm
            prompt_key: normalization/seniority
        skills_raw:
          - strategy: llm
            prompt_key: normalization/skills_raw
```

In `apps/api/tests/test_ats_detection.py`, extend the guard test:
`assert any(p.id == "greenhouse" for p in ats_portals)`.

- [ ] **Step 5: Run tests to confirm they pass**

Run: `make test-api`
Expected: PASS — namespacing test (refs `acme:100`/`globex:100`, raw id in the
spool part), config-load guard, and no regressions for ashby/lever.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/services/ingestion/discovery_run.py \
        config/portals.yml apps/api/tests/test_discovery_run_service.py \
        apps/api/tests/test_ats_detection.py
git commit -m "feat(ingestion): add Greenhouse ATS portal + external_id namespacing"
```

---

## Task 12: documentation

**Files:**
- Modify: `docs/components/ingestion/README.md`
- Modify: `docs/components/deduplication/README.md`
- Modify: `docs/future-plans.md`

- [ ] **Step 1: Document the ATS feature in the ingestion README**

Add an "ATS portals" section covering: the `ats:` template block + `{site}`
placeholder; one `IngestionPortal` per ATS system expanded per registered
company; the pre-normalization detection stage and the `skipped` normalizer
status; `external_id` namespacing for per-board id systems (greenhouse).

- [ ] **Step 2: Document the registry in the deduplication README**

Note that `ATS_DOMAIN_DENYLIST` is derived from `ats_registry.ATS_REGISTRY`
(templatable systems) unioned with non-templatable ATS hosts, and that
`match_ats` is the shared host→(system, slug) resolver.

- [ ] **Step 3: Record follow-ups in `docs/future-plans.md`**

Add: migrate single-company ATS portals (smartrecruiters/teamtailor/personio) to
the templated form; mark redirect `source_listing_refs` to skip the re-fetch;
add further ATS systems (Workable, etc.).

- [ ] **Step 4: Commit**

```bash
git add docs/components/ingestion/README.md docs/components/deduplication/README.md docs/future-plans.md
git commit -m "docs: document ATS portal discovery, detection, and registry"
```

---

## Self-Review

**Spec coverage:**
- ATS registry + `match_ats`, denylist derived → Tasks 1-2 (spec §1, M1). ✓
- Templated `ats` config + `{site}` materialization → Task 3 (spec §2, M4). ✓
- `Company.ats_portal`/`ats_slug` + migration → Task 4 (spec §4, M2). ✓
- Cheap non-LLM detection fields → Task 5 (spec §3, M3). ✓
- Detection decision flow (guard, already-on-ATS, apply_url/canonical/description, continue-no-create, active-system gate) → Task 6 (spec §5, M3). ✓
- Normalizer wiring + `skipped` status (no JobVersion/DedupJob) → Task 7 (spec §6, M3). ✓
- Per-company discovery expansion under one portal_uid; empty-company run → Task 8 (spec §7, M4). ✓
- Ashby vertical slice end-to-end → Task 9 (spec M4). ✓
- Lever → Task 10; Greenhouse + namespacing → Task 11 (spec M5). ✓
- Docs + future-plans (M6 follow-ups) → Task 12. ✓

**Spec refinement flagged:** the spec implied detection passes "active ATS
systems"; this plan makes `active_ats_systems` an explicit `detect(...)`
parameter and gates *every* skip (including company-already-on-ATS) on it, so no
job is skipped without an enabled templated portal. Behavior is a strict
superset of the spec's intent (no lost jobs). Registry-membership validation of
`ats.system` lives in `apps/api` (Task 9), not `config.py`, to keep
`packages/ingestion` from importing `packages/deduplication` (Global Constraints).

**Placeholder scan:** Task 7's test and Task 11's feed-split namespacing
boundary intentionally reference existing module helpers/contracts that the
implementer must confirm in-file (the exact `normalize_listing_callable` test
setup; whether `DiscoveredListing` is a Pydantic model vs dataclass). Both name
the precise decision and the assertion to add, not "TBD".

**Type consistency:** `match_ats(str|None)->AtsHit|None`, `AtsHit(system_id,
slug)`, `materialize_ats_portal(PortalConfig, str)->PortalConfig`,
`PortalConfig.ats: AtsTemplateConfig|None`, `Company.ats_portal/ats_slug:
str|None`, `extract_detection_fields(*, envelope, config)->DetectionFields`,
`AtsDetectionService.detect(*, is_ats_portal, active_ats_systems, envelope,
config, canonical_url)->AtsDetectionResult` are used identically across Tasks
1-11. ✓
