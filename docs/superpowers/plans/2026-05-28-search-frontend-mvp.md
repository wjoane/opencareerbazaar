# Search Frontend MVP — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the placeholder Next.js page with an MVP search experience: cluster feed, four primary filters, advanced-filters sheet, fullscreen-overlay cluster detail via Next.js intercepting routes, portal icons. Also ship three additive backend changes the frontend depends on.

**Architecture:** Single Next.js App Router app under `apps/web`. URL search params are the single source of truth for filter/sort/page state. Server Components prefetch the first page; a client `<ClusterList>` owns subsequent filter/page changes via TanStack Query keyed on the parsed filter object. Cluster detail uses a parallel `@modal` slot + a `(.)jobs/[id]` interceptor — same component, two presentations.

**Tech Stack:** Next.js (App Router) · React 19 · TypeScript strict · Tailwind CSS · shadcn/ui (Radix) · TanStack Query · zod · `react-markdown` + `rehype-sanitize` · `next-themes` · Vitest + RTL · Playwright. Backend: FastAPI + SQLAlchemy 2 + Pydantic v2 + Alembic.

**Spec:** `docs/superpowers/specs/2026-05-28-search-frontend-mvp-design.md`.

---

## File map

### Backend — new

- `apps/api/alembic/versions/0004_add_portal_icon.py`
- `apps/api/tests/test_search_frontend_backend.py` *(new tests for skills_exclude / exclude_unknown / portal icon)*

### Backend — modified

- `packages/ingestion/src/jobfitengine_ingestion/config.py` — add `icon` field to `PortalConfig`
- `packages/ingestion/tests/test_portal_config.py` — add cases for icon validation
- `apps/api/app/models/ingestion.py` — add `icon_filename` column to `IngestionPortal`
- `apps/api/app/services/ingestion/service.py` — extend `_upsert_portal` to track `icon_filename`
- `apps/api/tests/test_ingestion_service.py` — extend portal-upsert assertions
- `apps/api/app/schemas/clusters.py` — add `ExcludeUnknownField` enum; add `skills_exclude`, `exclude_unknown` to `ClusterFilters`; add cross-field validator; add `portal_icon_filename` to `ClusterMemberJob`
- `apps/api/app/services/clusters/service.py` — apply new filters; include `icon_filename` in member load
- `apps/api/tests/test_cluster_api.py` — extend with new filter cases

### Frontend — new

```
apps/web/
├── tailwind.config.ts
├── postcss.config.js
├── next.config.mjs
├── tsconfig.json
├── components.json                # shadcn config
├── vitest.config.ts
├── playwright.config.ts
├── .env-example
├── .env.local                      # gitignored, dev-only
├── public/
│   └── portal-icons/
│       ├── lever.svg
│       ├── ashby.svg
│       ├── realworkfromanywhere.svg
│       ├── workew.svg
│       ├── actiris-brussels.svg
│       ├── weworkremotely.svg
│       └── remotive.svg
├── src/
│   ├── app/
│   │   ├── globals.css
│   │   ├── layout.tsx              # MODIFY existing
│   │   ├── page.tsx                # MODIFY existing — becomes home (RSC)
│   │   ├── providers.tsx
│   │   ├── jobs/[id]/page.tsx
│   │   ├── @modal/
│   │   │   ├── default.tsx
│   │   │   └── (.)jobs/[id]/page.tsx
│   │   ├── about/page.tsx
│   │   ├── how-it-works/page.tsx
│   │   ├── faq/page.tsx
│   │   ├── contact/page.tsx
│   │   ├── privacy/page.tsx
│   │   ├── terms/page.tsx
│   │   ├── cookies/page.tsx
│   │   ├── for-employers/page.tsx
│   │   └── auth/
│   │       ├── sign-in/page.tsx
│   │       ├── sign-up/page.tsx
│   │       └── reset-password/page.tsx
│   ├── components/
│   │   ├── ui/                     # shadcn-generated
│   │   ├── layout/
│   │   │   ├── header.tsx
│   │   │   ├── footer.tsx
│   │   │   └── container.tsx
│   │   ├── stub-content.tsx
│   │   └── theme-provider.tsx
│   ├── features/jobs/
│   │   ├── api.ts
│   │   ├── filter-schema.ts
│   │   └── components/
│   │       ├── cluster-list.tsx
│   │       ├── cluster-row.tsx
│   │       ├── primary-filter-bar.tsx
│   │       ├── advanced-filters-sheet.tsx
│   │       ├── pagination-bar.tsx
│   │       ├── cluster-detail.tsx
│   │       ├── cluster-detail-overlay.tsx
│   │       ├── portal-icon.tsx
│   │       └── portal-link.tsx
│   └── lib/
│       ├── api-client.ts
│       ├── query-client.ts
│       ├── format.ts
│       ├── countries.ts
│       └── utils.ts                # cn() helper for shadcn
└── tests/
    ├── unit/
    │   ├── filter-schema.test.ts
    │   ├── cluster-row.test.tsx
    │   ├── pagination-bar.test.tsx
    │   ├── portal-icon.test.tsx
    │   └── portal-link.test.tsx
    └── e2e/
        ├── home.spec.ts
        ├── filters.spec.ts
        └── cluster-detail.spec.ts
```

### Frontend — modified

- `apps/web/package.json` — new deps (listed in Task 8)
- `apps/web/src/app/layout.tsx` — wire providers + render `{children}` and `{modal}` slot
- `apps/web/src/app/page.tsx` — replace with RSC home shell
- `apps/web/README.md` — point at the new structure
- `.env-example` (root) — document `NEXT_PUBLIC_API_BASE_URL`

---

## Order of work

Tasks 1–7 (plus Task 4b) land the backend changes first (no consumer yet, but tests prove correctness). Tasks 8–31 deliver the frontend, with foundation (deps, config, primitives) before features, and stub pages last because they're trivial. E2E tests at the end run against the live backend.

---

## Task 1: Add `icon` field to portal config (TDD)

**Files:**
- Modify: `packages/ingestion/src/jobfitengine_ingestion/config.py` (the `PortalConfig` class around line 315)
- Modify: `packages/ingestion/tests/test_portal_config.py`

- [ ] **Step 1: Write the failing tests**

Append to `packages/ingestion/tests/test_portal_config.py`:

```python
import pytest
from pathlib import Path

from jobfitengine_ingestion.config import load_portal_config


_VALID_PORTAL_BODY = """
version: 1
portals:
  - id: demo
    name: Demo
    enabled: true
    base_url: https://example.com
    default_driver: html
    icon: {icon_value}
    discovery:
      full:
        start_urls: ["/"]
    scraping:
      driver: html
      detail_url_template: /j/{{external_id}}
"""


def test_portal_icon_accepts_svg(tmp_path: Path) -> None:
    body = _VALID_PORTAL_BODY.format(icon_value="demo.svg")
    path = _write(tmp_path, body)
    doc = load_portal_config(path, env={})
    assert doc.portals[0].icon == "demo.svg"


def test_portal_icon_accepts_png(tmp_path: Path) -> None:
    body = _VALID_PORTAL_BODY.format(icon_value="demo.png")
    path = _write(tmp_path, body)
    doc = load_portal_config(path, env={})
    assert doc.portals[0].icon == "demo.png"


def test_portal_icon_defaults_to_none(tmp_path: Path) -> None:
    body = """
version: 1
portals:
  - id: demo
    name: Demo
    enabled: true
    base_url: https://example.com
    default_driver: html
    discovery:
      full:
        start_urls: ["/"]
    scraping:
      driver: html
      detail_url_template: /j/{external_id}
"""
    path = _write(tmp_path, body)
    doc = load_portal_config(path, env={})
    assert doc.portals[0].icon is None


@pytest.mark.parametrize(
    "bad_icon",
    ["../escape.svg", "sub/dir.svg", "demo.gif", "demo", "a" * 65 + ".svg"],
)
def test_portal_icon_invalid_rejected(tmp_path: Path, bad_icon: str) -> None:
    body = _VALID_PORTAL_BODY.format(icon_value=bad_icon)
    path = _write(tmp_path, body)
    with pytest.raises(Exception):
        load_portal_config(path, env={})
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd packages/ingestion && python -m pytest tests/test_portal_config.py -k "portal_icon" -v
```

Expected: tests FAIL (no `icon` attr on `PortalConfig`, or `extra: forbid` rejects the `icon` key).

- [ ] **Step 3: Implement the icon field**

In `packages/ingestion/src/jobfitengine_ingestion/config.py`, add to `PortalConfig` (after `enabled`):

```python
from pydantic import field_validator

class PortalConfig(_Strict):
    id: str
    name: str
    enabled: bool = True
    icon: str | None = None
    base_url: str
    ...

    @field_validator("icon")
    @classmethod
    def _icon_filename_shape(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if "/" in value or "\\" in value:
            raise ValueError("icon must be a bare filename (no path separators)")
        if len(value) > 64:
            raise ValueError("icon filename must be ≤ 64 characters")
        lowered = value.lower()
        if not lowered.endswith((".svg", ".png", ".webp")):
            raise ValueError("icon must end with .svg, .png, or .webp")
        return value
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd packages/ingestion && python -m pytest tests/test_portal_config.py -v
```

Expected: ALL tests pass (including the new icon ones and all pre-existing ones).

- [ ] **Step 5: Commit**

```bash
git add packages/ingestion/src/jobfitengine_ingestion/config.py \
        packages/ingestion/tests/test_portal_config.py
git commit -m "Portal config: add optional icon field with shape validation

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 2: Add `icon_filename` column on `ingestion_portals` (model + migration)

**Files:**
- Modify: `apps/api/app/models/ingestion.py` (`IngestionPortal` class around line 64)
- Create: `apps/api/alembic/versions/0004_add_portal_icon.py`
- Modify: `apps/api/tests/test_ingestion_models.py`

- [ ] **Step 1: Write a failing model test**

Append to `apps/api/tests/test_ingestion_models.py` (or create the test in the existing module — match the style of nearby tests):

```python
def test_ingestion_portal_has_icon_filename(in_memory_session) -> None:
    from app.models.ingestion import IngestionPortal

    portal = IngestionPortal(
        portal_id="demo",
        name="Demo",
        enabled=True,
        icon_filename="demo.svg",
    )
    in_memory_session.add(portal)
    in_memory_session.flush()
    assert portal.icon_filename == "demo.svg"


def test_ingestion_portal_icon_filename_nullable(in_memory_session) -> None:
    from app.models.ingestion import IngestionPortal

    portal = IngestionPortal(portal_id="demo2", name="Demo2", enabled=True)
    in_memory_session.add(portal)
    in_memory_session.flush()
    assert portal.icon_filename is None
```

If `in_memory_session` doesn't exist as a fixture in this file, copy the pattern used in `test_canonical_models.py` (an in-memory SQLite session created in a local fixture).

- [ ] **Step 2: Run test to verify it fails**

```bash
cd apps/api && python -m pytest tests/test_ingestion_models.py -k "icon_filename" -v
```

Expected: FAIL — `IngestionPortal` has no `icon_filename` attribute.

- [ ] **Step 3: Add the column to the model**

In `apps/api/app/models/ingestion.py`, inside `IngestionPortal` (after `enabled`):

```python
icon_filename: Mapped[str | None] = mapped_column(String(64), nullable=True)
```

- [ ] **Step 4: Run test to verify it passes**

```bash
cd apps/api && python -m pytest tests/test_ingestion_models.py -k "icon_filename" -v
```

Expected: PASS.

- [ ] **Step 5: Create the Alembic migration**

Create `apps/api/alembic/versions/0004_add_portal_icon.py`:

```python
"""add icon_filename to ingestion_portals

Revision ID: 0004_add_portal_icon
Revises: 0003_dedup_schema
Create Date: 2026-05-28 10:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_add_portal_icon"
down_revision: Union[str, None] = "0003_dedup_schema"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "ingestion_portals",
        sa.Column("icon_filename", sa.String(length=64), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("ingestion_portals", "icon_filename")
```

- [ ] **Step 6: Smoke-test the migration**

If Postgres is up via the dev compose stack:

```bash
make db-migrate
```

Expected: revision `0004_add_portal_icon` reported as applied; `\d ingestion_portals` in psql shows `icon_filename varchar(64)` nullable.

If Postgres isn't available locally, skip this step — CI will catch a broken migration.

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/models/ingestion.py \
        apps/api/alembic/versions/0004_add_portal_icon.py \
        apps/api/tests/test_ingestion_models.py
git commit -m "Ingestion portals: add icon_filename column

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 3: Sync `icon` from YAML → `icon_filename` on upsert

**Files:**
- Modify: `apps/api/app/services/ingestion/service.py` (`_upsert_portal` around line 368)
- Modify: `apps/api/tests/test_ingestion_service.py`

- [ ] **Step 1: Write failing test**

Append to `apps/api/tests/test_ingestion_service.py` (model the test after existing portal-upsert assertions; pattern in adjacent tests):

```python
def test_upsert_portal_writes_icon_filename(make_service, make_portal_config) -> None:
    service = make_service()
    portal_cfg = make_portal_config(id="demo", icon="demo.svg")

    with service._session_factory() as s:
        row = service._upsert_portal(s, portal_cfg)
        s.commit()

    with service._session_factory() as s:
        again = s.get(type(row), row.id)
        assert again.icon_filename == "demo.svg"


def test_upsert_portal_icon_filename_update(make_service, make_portal_config) -> None:
    service = make_service()
    cfg1 = make_portal_config(id="demo", icon="old.svg")
    cfg2 = make_portal_config(id="demo", icon="new.svg")

    with service._session_factory() as s:
        service._upsert_portal(s, cfg1)
        s.commit()
    with service._session_factory() as s:
        service._upsert_portal(s, cfg2)
        s.commit()
    with service._session_factory() as s:
        from app.models.ingestion import IngestionPortal
        from sqlalchemy import select
        row = s.execute(select(IngestionPortal).where(IngestionPortal.portal_id == "demo")).scalar_one()
        assert row.icon_filename == "new.svg"
```

If `make_service` / `make_portal_config` helpers don't already exist in this test file, reuse whatever pattern the file currently uses to instantiate the ingestion service and build a `PortalConfig` — duplicate the minimal setup inline rather than introducing new fixtures.

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd apps/api && python -m pytest tests/test_ingestion_service.py -k "icon_filename" -v
```

Expected: FAIL — `_upsert_portal` does not write `icon_filename`.

- [ ] **Step 3: Update `_upsert_portal`**

In `apps/api/app/services/ingestion/service.py`, edit `_upsert_portal` (around line 368):

```python
def _upsert_portal(
    self, session: Session, portal: PortalConfig
) -> IngestionPortal:
    row = session.execute(
        select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
    ).scalar_one_or_none()
    if row is None:
        row = IngestionPortal(
            portal_id=portal.id,
            name=portal.name,
            enabled=portal.enabled,
            icon_filename=portal.icon,
            created_at=self._clock(),
            updated_at=self._clock(),
        )
        session.add(row)
        session.flush()
        return row
    if (
        row.name != portal.name
        or row.enabled != portal.enabled
        or row.icon_filename != portal.icon
    ):
        row.name = portal.name
        row.enabled = portal.enabled
        row.icon_filename = portal.icon
        row.updated_at = self._clock()
    return row
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd apps/api && python -m pytest tests/test_ingestion_service.py -v
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/ingestion/service.py \
        apps/api/tests/test_ingestion_service.py
git commit -m "Ingestion service: sync portal icon into icon_filename on upsert

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 4: Expose `portal_icon_filename` on cluster member jobs (TDD)

**Files:**
- Modify: `apps/api/app/schemas/clusters.py` (`ClusterMemberJob` around line 112)
- Modify: `apps/api/app/services/clusters/service.py` (`ClusterMemberJob` construction around line 105)
- Modify: `apps/api/tests/test_cluster_api.py`

- [ ] **Step 1: Write failing test**

Append a test to `apps/api/tests/test_cluster_api.py`, modeled on the existing `_make_portal` / `_make_job` helpers near the top of the file:

```python
def test_cluster_detail_includes_portal_icon_filename(db: Session) -> None:
    cluster = _make_cluster(db, title="With icon")
    portal = _make_portal(db, portal_id="p-icon", name="P Icon")
    portal.icon_filename = "p-icon.svg"
    db.flush()
    company = _make_company(db)
    _make_job(db, cluster=cluster, portal=portal, company=company)
    db.commit()

    result = ClusterQueryService(db).get(cluster.id)
    assert result is not None
    assert len(result.members) == 1
    assert result.members[0].portal_icon_filename == "p-icon.svg"


def test_cluster_detail_member_icon_is_null_when_unset(db: Session) -> None:
    cluster = _make_cluster(db, title="No icon")
    portal = _make_portal(db, portal_id="p-noicon", name="No icon")
    company = _make_company(db)
    _make_job(db, cluster=cluster, portal=portal, company=company)
    db.commit()

    result = ClusterQueryService(db).get(cluster.id)
    assert result is not None
    assert result.members[0].portal_icon_filename is None
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd apps/api && python -m pytest tests/test_cluster_api.py -k "portal_icon_filename" -v
```

Expected: FAIL — schema does not have the field.

- [ ] **Step 3: Add the field to the schema**

In `apps/api/app/schemas/clusters.py` modify `ClusterMemberJob`:

```python
class ClusterMemberJob(BaseModel):
    job_id: uuid.UUID
    canonical_url: str
    portal_id: str
    portal_name: str
    portal_icon_filename: str | None = None
```

- [ ] **Step 4: Populate the field in the service**

In `apps/api/app/services/clusters/service.py`, edit the `members` comprehension inside `get()`:

```python
members = [
    ClusterMemberJob(
        job_id=j.id,
        canonical_url=j.canonical_url,
        portal_id=portals_by_id[j.portal_uid].portal_id,
        portal_name=portals_by_id[j.portal_uid].name,
        portal_icon_filename=portals_by_id[j.portal_uid].icon_filename,
    )
    for j in jobs
    if j.portal_uid in portals_by_id
]
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd apps/api && python -m pytest tests/test_cluster_api.py -v
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/schemas/clusters.py \
        apps/api/app/services/clusters/service.py \
        apps/api/tests/test_cluster_api.py
git commit -m "Cluster API: expose portal_icon_filename on member jobs

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 4b: Expose member portal previews on `ClusterSummary` (TDD)

Without this, the home-page row's portal-icon stack has no data. Additive change: each search result includes up to N portal previews; the frontend slices to 3.

**Files:**
- Modify: `apps/api/app/schemas/clusters.py` (`ClusterSummary` around line 74; add new `ClusterSourcePortalSummary` model)
- Modify: `apps/api/app/services/clusters/service.py` (`_to_summary` around line 225; load member portals per cluster in `search`)
- Modify: `apps/api/tests/test_cluster_api.py`

- [ ] **Step 1: Write failing tests**

Append to `apps/api/tests/test_cluster_api.py`:

```python
def test_search_includes_source_portals(db: Session) -> None:
    cluster = _make_cluster(db, title="Multi-portal")
    company = _make_company(db)
    p_lever = _make_portal(db, portal_id="lever-x", name="Lever X")
    p_lever.icon_filename = "lever.svg"
    p_ashby = _make_portal(db, portal_id="ashby-x", name="Ashby X")
    p_ashby.icon_filename = None
    db.flush()
    _make_job(db, cluster=cluster, portal=p_lever, company=company, url="https://a.example/1")
    _make_job(db, cluster=cluster, portal=p_ashby, company=company, url="https://b.example/2")
    db.commit()

    result = ClusterQueryService(db).search(ClusterSearchRequest())

    assert result.total == 1
    summary = result.items[0]
    portals_by_id = {p.portal_id: p for p in summary.source_portals}
    assert set(portals_by_id) == {"lever-x", "ashby-x"}
    assert portals_by_id["lever-x"].portal_icon_filename == "lever.svg"
    assert portals_by_id["ashby-x"].portal_icon_filename is None


def test_search_source_portals_capped_at_five(db: Session) -> None:
    cluster = _make_cluster(db, title="Crowd")
    company = _make_company(db)
    for i in range(7):
        portal = _make_portal(db, portal_id=f"p-{i}", name=f"P{i}")
        _make_job(db, cluster=cluster, portal=portal, company=company, url=f"https://x/{i}")
    db.commit()

    result = ClusterQueryService(db).search(ClusterSearchRequest())
    assert len(result.items[0].source_portals) == 5
```

- [ ] **Step 2: Run — fail**

```bash
cd apps/api && python -m pytest tests/test_cluster_api.py -k "source_portals" -v
```

Expected: FAIL — `ClusterSummary` has no `source_portals`.

- [ ] **Step 3: Extend the schema**

In `apps/api/app/schemas/clusters.py`:

```python
class ClusterSourcePortalSummary(BaseModel):
    portal_id: str
    portal_name: str
    portal_icon_filename: str | None = None


class ClusterSummary(BaseModel):
    id: uuid.UUID
    title: str
    member_count: int
    posted_at: datetime | None
    employment_type: EmploymentType | None
    seniority: Seniority | None
    remote_policy: RemotePolicy | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    salary_period: SalaryPeriod | None
    locations: list[ClusterLocationSummary]
    skills: list[str] | None
    source_portals: list[ClusterSourcePortalSummary] = Field(default_factory=list)
```

- [ ] **Step 4: Populate in the service**

In `apps/api/app/services/clusters/service.py`:

```python
# Inside ClusterQueryService.search, after fetching rows:
cluster_ids = [c.id for c in rows]
portals_by_cluster: dict[uuid.UUID, list[ClusterSourcePortalSummary]] = {cid: [] for cid in cluster_ids}
if cluster_ids:
    join_rows = self._s.execute(
        select(Job.cluster_id, IngestionPortal.portal_id, IngestionPortal.name, IngestionPortal.icon_filename)
        .join(IngestionPortal, IngestionPortal.id == Job.portal_uid)
        .where(Job.cluster_id.in_(cluster_ids))
    ).all()
    for cluster_id, portal_id, portal_name, icon_filename in join_rows:
        bucket = portals_by_cluster.setdefault(cluster_id, [])
        if len(bucket) < 5 and not any(p.portal_id == portal_id for p in bucket):
            bucket.append(
                ClusterSourcePortalSummary(
                    portal_id=portal_id,
                    portal_name=portal_name,
                    portal_icon_filename=icon_filename,
                )
            )

return ClusterSearchResponse(
    total=total,
    limit=request.page.limit,
    offset=request.page.offset,
    items=[self._to_summary(c, portals_by_cluster.get(c.id, [])) for c in rows],
)
```

And update `_to_summary` signature:

```python
def _to_summary(
    self, c: JobCluster, source_portals: list[ClusterSourcePortalSummary]
) -> ClusterSummary:
    return ClusterSummary(
        ...
        source_portals=source_portals,
    )
```

Add import:

```python
from app.schemas.clusters import (
    ...
    ClusterSourcePortalSummary,
)
```

- [ ] **Step 5: Run — pass**

```bash
cd apps/api && python -m pytest tests/test_cluster_api.py -v
```

Expected: all tests pass (existing ones still green; the two new ones now pass).

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/schemas/clusters.py \
        apps/api/app/services/clusters/service.py \
        apps/api/tests/test_cluster_api.py
git commit -m "Cluster search: include up to 5 source portal previews per result

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 5: `skills_exclude` filter (schema, validator, service, tests)

**Files:**
- Modify: `apps/api/app/schemas/clusters.py`
- Modify: `apps/api/app/services/clusters/service.py` (`_apply_filters` around line 173)
- Create: `apps/api/tests/test_search_frontend_backend.py`

- [ ] **Step 1: Create the failing test file**

Create `apps/api/tests/test_search_frontend_backend.py`:

```python
"""Backend tests for M6 (search frontend) additive API changes."""
from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from app.schemas.clusters import (
    ClusterFilters,
    ClusterSearchRequest,
    ExcludeUnknownField,
)
from app.services.clusters.service import ClusterQueryService

from tests.test_cluster_api import _make_cluster, db  # reuse fixture + helper


def test_skills_exclude_filters_clusters(db: Session) -> None:
    _make_cluster(db, title="A", skills=["python", "fastapi"])
    _make_cluster(db, title="B", skills=["python", "django"])
    _make_cluster(db, title="C", skills=["python"])
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(skills_exclude=["django"]))
    )

    titles = sorted(c.title for c in result.items)
    assert titles == ["A", "C"]


def test_skills_exclude_case_insensitive(db: Session) -> None:
    _make_cluster(db, title="A", skills=["python", "Django"])
    _make_cluster(db, title="B", skills=["python"])
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(skills_exclude=["DJANGO"]))
    )
    assert [c.title for c in result.items] == ["B"]


def test_skills_and_skills_exclude_combine(db: Session) -> None:
    _make_cluster(db, title="A", skills=["python", "fastapi"])
    _make_cluster(db, title="B", skills=["python", "django"])
    _make_cluster(db, title="C", skills=["python", "fastapi", "django"])
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(skills=["python", "fastapi"], skills_exclude=["django"])
        )
    )
    assert [c.title for c in result.items] == ["A"]


def test_skills_overlap_rejected_at_validation() -> None:
    with pytest.raises(ValueError, match="overlap|same skill"):
        ClusterFilters(skills=["python"], skills_exclude=["Python"])
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd apps/api && python -m pytest tests/test_search_frontend_backend.py -v
```

Expected: FAIL — `ClusterFilters` does not accept `skills_exclude`; `ExcludeUnknownField` import fails.

- [ ] **Step 3: Extend the schema**

In `apps/api/app/schemas/clusters.py`:

```python
from pydantic import BaseModel, Field, model_validator


class ExcludeUnknownField(StrEnum):
    EMPLOYMENT_TYPE = "employment_type"
    SENIORITY = "seniority"
    REMOTE_POLICY = "remote_policy"
    CONTRACT_TERM = "contract_term"
    VISA_SPONSORSHIP = "visa_sponsorship"
    EDUCATION_MIN = "education_min"
    SALARY = "salary"
    COUNTRY = "country"
    SKILLS = "skills"


class ClusterFilters(BaseModel):
    employment_type: list[EmploymentType] | None = None
    seniority: list[Seniority] | None = None
    remote_policy: list[RemotePolicy] | None = None
    contract_term: list[ContractTerm] | None = None
    visa_sponsorship: list[VisaSponsorship] | None = None
    education_min: EducationLevel | None = None
    salary_min: Decimal | None = None
    salary_max: Decimal | None = None
    salary_currency: str | None = None
    salary_period: SalaryPeriod | None = None
    country_iso2: list[str] | None = None
    skills: list[str] | None = None
    skills_exclude: list[str] | None = None
    exclude_unknown: list[ExcludeUnknownField] | None = None

    @model_validator(mode="after")
    def _skills_no_overlap(self) -> "ClusterFilters":
        if not self.skills or not self.skills_exclude:
            return self
        inc = {s.lower() for s in self.skills}
        exc = {s.lower() for s in self.skills_exclude}
        overlap = inc & exc
        if overlap:
            raise ValueError(
                f"skills and skills_exclude must not overlap; "
                f"same skill listed in both: {sorted(overlap)}"
            )
        return self
```

- [ ] **Step 4: Apply the filter in the service**

In `apps/api/app/services/clusters/service.py` extend `_apply_filters` — directly after the existing `skills` block, add:

```python
if filters.skills_exclude:
    normalized_excl = [s.lower() for s in filters.skills_exclude]
    try:
        dialect = self._s.bind.dialect.name  # type: ignore[union-attr]
    except AttributeError:
        dialect = "postgresql"
    if dialect == "postgresql":
        stmt = stmt.where(~JobCluster.skills.op("&&")(normalized_excl))
    else:
        for skill in normalized_excl:
            stmt = stmt.where(
                ~func.lower(cast(JobCluster.skills, Text)).like(f'%"{skill}"%')
            )
```

- [ ] **Step 5: Run tests to verify they pass**

```bash
cd apps/api && python -m pytest tests/test_search_frontend_backend.py -v
```

Expected: PASS for the four `skills_exclude` tests + the validator test.

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/schemas/clusters.py \
        apps/api/app/services/clusters/service.py \
        apps/api/tests/test_search_frontend_backend.py
git commit -m "Cluster search: add skills_exclude filter with overlap validator

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 6: `exclude_unknown` filter — simple enums

**Files:**
- Modify: `apps/api/app/services/clusters/service.py`
- Modify: `apps/api/tests/test_search_frontend_backend.py`

- [ ] **Step 1: Write failing tests**

Append to `apps/api/tests/test_search_frontend_backend.py`:

```python
from jobfitengine_normalization.enums import EmploymentType, Seniority


def test_exclude_unknown_employment_type(db: Session) -> None:
    _make_cluster(db, title="Typed", employment_type=EmploymentType.FULL_TIME)
    _make_cluster(db, title="Untyped")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                exclude_unknown=[ExcludeUnknownField.EMPLOYMENT_TYPE]
            )
        )
    )
    assert [c.title for c in result.items] == ["Typed"]


def test_exclude_unknown_multiple_fields(db: Session) -> None:
    _make_cluster(
        db,
        title="Full",
        employment_type=EmploymentType.FULL_TIME,
        seniority=Seniority.SENIOR,
    )
    _make_cluster(db, title="Partial", employment_type=EmploymentType.FULL_TIME)
    _make_cluster(db, title="Empty")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                exclude_unknown=[
                    ExcludeUnknownField.EMPLOYMENT_TYPE,
                    ExcludeUnknownField.SENIORITY,
                ]
            )
        )
    )
    assert [c.title for c in result.items] == ["Full"]


def test_exclude_unknown_education_min(db: Session) -> None:
    from jobfitengine_normalization.enums import EducationLevel

    _make_cluster(db, title="Has Edu", education_min=EducationLevel.BACHELOR)
    _make_cluster(db, title="No Edu")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                exclude_unknown=[ExcludeUnknownField.EDUCATION_MIN]
            )
        )
    )
    assert [c.title for c in result.items] == ["Has Edu"]


def test_exclude_unknown_with_value_filter_is_noop(db: Session) -> None:
    _make_cluster(db, title="FT", employment_type=EmploymentType.FULL_TIME)
    _make_cluster(db, title="None")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                employment_type=[EmploymentType.FULL_TIME],
                exclude_unknown=[ExcludeUnknownField.EMPLOYMENT_TYPE],
            )
        )
    )
    assert [c.title for c in result.items] == ["FT"]
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd apps/api && python -m pytest tests/test_search_frontend_backend.py -k "exclude_unknown" -v
```

Expected: FAIL — service does not honour `exclude_unknown`.

- [ ] **Step 3: Implement simple-enum cases in the service**

In `apps/api/app/services/clusters/service.py`, add this block near the end of `_apply_filters` (immediately before `return stmt`):

```python
if filters.exclude_unknown:
    simple_columns = {
        ExcludeUnknownField.EMPLOYMENT_TYPE: JobCluster.employment_type,
        ExcludeUnknownField.SENIORITY: JobCluster.seniority,
        ExcludeUnknownField.REMOTE_POLICY: JobCluster.remote_policy,
        ExcludeUnknownField.CONTRACT_TERM: JobCluster.contract_term,
        ExcludeUnknownField.VISA_SPONSORSHIP: JobCluster.visa_sponsorship,
        ExcludeUnknownField.EDUCATION_MIN: JobCluster.education_min,
    }
    for field in filters.exclude_unknown:
        if field in simple_columns:
            stmt = stmt.where(simple_columns[field].is_not(None))
```

Add the import at the top of the file:

```python
from app.schemas.clusters import (
    ...
    ExcludeUnknownField,
)
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd apps/api && python -m pytest tests/test_search_frontend_backend.py -k "exclude_unknown" -v
```

Expected: the four enum-field tests PASS.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/clusters/service.py \
        apps/api/tests/test_search_frontend_backend.py
git commit -m "Cluster search: exclude_unknown for simple enum fields

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 7: `exclude_unknown` filter — salary / country / skills

**Files:**
- Modify: `apps/api/app/services/clusters/service.py`
- Modify: `apps/api/tests/test_search_frontend_backend.py`

- [ ] **Step 1: Write failing tests**

Append:

```python
from decimal import Decimal


def test_exclude_unknown_salary(db: Session) -> None:
    _make_cluster(db, title="With min", salary_min=Decimal("50000"))
    _make_cluster(db, title="With max", salary_max=Decimal("90000"))
    _make_cluster(db, title="Neither")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(exclude_unknown=[ExcludeUnknownField.SALARY])
        )
    )
    titles = sorted(c.title for c in result.items)
    assert titles == ["With max", "With min"]


def test_exclude_unknown_country(db: Session) -> None:
    from app.models.cluster import JobClusterLocation

    with_country = _make_cluster(db, title="With country")
    db.add(
        JobClusterLocation(
            cluster_id=with_country.id,
            country_iso2="BE",
            raw_text="Brussels",
            is_primary=True,
        )
    )
    no_country = _make_cluster(db, title="No country")
    db.add(
        JobClusterLocation(
            cluster_id=no_country.id,
            country_iso2=None,
            raw_text="Remote",
            is_primary=True,
        )
    )
    _make_cluster(db, title="No location")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(exclude_unknown=[ExcludeUnknownField.COUNTRY])
        )
    )
    assert [c.title for c in result.items] == ["With country"]


def test_exclude_unknown_skills(db: Session) -> None:
    _make_cluster(db, title="With skills", skills=["python"])
    _make_cluster(db, title="Empty skills", skills=[])
    _make_cluster(db, title="Null skills")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(exclude_unknown=[ExcludeUnknownField.SKILLS])
        )
    )
    assert [c.title for c in result.items] == ["With skills"]
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd apps/api && python -m pytest tests/test_search_frontend_backend.py -k "exclude_unknown_salary or exclude_unknown_country or exclude_unknown_skills" -v
```

Expected: FAIL.

- [ ] **Step 3: Implement the composite cases**

In `apps/api/app/services/clusters/service.py`, extend the `exclude_unknown` block:

```python
from sqlalchemy import or_, exists

if filters.exclude_unknown:
    simple_columns = {
        ExcludeUnknownField.EMPLOYMENT_TYPE: JobCluster.employment_type,
        ExcludeUnknownField.SENIORITY: JobCluster.seniority,
        ExcludeUnknownField.REMOTE_POLICY: JobCluster.remote_policy,
        ExcludeUnknownField.CONTRACT_TERM: JobCluster.contract_term,
        ExcludeUnknownField.VISA_SPONSORSHIP: JobCluster.visa_sponsorship,
        ExcludeUnknownField.EDUCATION_MIN: JobCluster.education_min,
    }
    try:
        dialect = self._s.bind.dialect.name  # type: ignore[union-attr]
    except AttributeError:
        dialect = "postgresql"
    for field in filters.exclude_unknown:
        if field in simple_columns:
            stmt = stmt.where(simple_columns[field].is_not(None))
        elif field == ExcludeUnknownField.SALARY:
            stmt = stmt.where(
                or_(
                    JobCluster.salary_min.is_not(None),
                    JobCluster.salary_max.is_not(None),
                )
            )
        elif field == ExcludeUnknownField.COUNTRY:
            stmt = stmt.where(
                select(JobClusterLocation.id)
                .where(
                    JobClusterLocation.cluster_id == JobCluster.id,
                    JobClusterLocation.country_iso2.is_not(None),
                )
                .exists()
            )
        elif field == ExcludeUnknownField.SKILLS:
            if dialect == "postgresql":
                stmt = stmt.where(
                    JobCluster.skills.is_not(None),
                    func.coalesce(func.array_length(JobCluster.skills, 1), 0) > 0,
                )
            else:
                stmt = stmt.where(
                    JobCluster.skills.is_not(None),
                    func.length(cast(JobCluster.skills, Text)) > 2,
                )
```

Make sure `or_` is imported at the top of the file (it lives in `sqlalchemy`).

- [ ] **Step 4: Run tests to verify they pass**

```bash
cd apps/api && python -m pytest tests/test_search_frontend_backend.py -v
```

Expected: all tests in the new module pass.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/clusters/service.py \
        apps/api/tests/test_search_frontend_backend.py
git commit -m "Cluster search: exclude_unknown for salary, country, skills

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 8: Web — install deps and configure Tailwind / TypeScript / Next

**Files:**
- Modify: `apps/web/package.json`
- Create: `apps/web/tailwind.config.ts`
- Create: `apps/web/postcss.config.js`
- Create: `apps/web/next.config.mjs`
- Create: `apps/web/tsconfig.json`
- Create: `apps/web/src/app/globals.css`
- Create: `apps/web/src/lib/utils.ts`
- Modify: `apps/web/src/app/layout.tsx`

- [ ] **Step 1: Pin Next + React + Tailwind versions, add new deps**

Replace `apps/web/package.json` with:

```json
{
  "name": "jobfitengine-web",
  "version": "0.1.0",
  "private": true,
  "scripts": {
    "dev": "next dev",
    "build": "next build",
    "start": "next start",
    "lint": "next lint",
    "format": "prettier --write .",
    "test": "vitest run",
    "test:watch": "vitest",
    "test:e2e": "playwright test"
  },
  "dependencies": {
    "@radix-ui/react-dialog": "^1.1.2",
    "@radix-ui/react-popover": "^1.1.2",
    "@radix-ui/react-select": "^2.1.2",
    "@radix-ui/react-slot": "^1.1.0",
    "@radix-ui/react-tooltip": "^1.1.4",
    "@tanstack/react-query": "^5.59.0",
    "@tanstack/react-query-devtools": "^5.59.0",
    "@tanstack/react-table": "^8.20.5",
    "class-variance-authority": "^0.7.0",
    "clsx": "^2.1.1",
    "cmdk": "^1.0.0",
    "lucide-react": "^0.453.0",
    "next": "15.0.3",
    "next-themes": "^0.4.3",
    "react": "19.0.0-rc-66855b96-20241106",
    "react-dom": "19.0.0-rc-66855b96-20241106",
    "react-markdown": "^9.0.1",
    "rehype-sanitize": "^6.0.0",
    "remark-gfm": "^4.0.0",
    "tailwind-merge": "^2.5.4",
    "tailwindcss-animate": "^1.0.7",
    "zod": "^3.23.8"
  },
  "devDependencies": {
    "@playwright/test": "^1.48.0",
    "@testing-library/jest-dom": "^6.6.3",
    "@testing-library/react": "^16.0.1",
    "@testing-library/user-event": "^14.5.2",
    "@types/node": "^22.7.7",
    "@types/react": "^18.3.12",
    "@types/react-dom": "^18.3.1",
    "autoprefixer": "^10.4.20",
    "eslint": "^9.13.0",
    "eslint-config-next": "15.0.3",
    "jsdom": "^25.0.1",
    "postcss": "^8.4.47",
    "prettier": "^3.3.3",
    "tailwindcss": "^3.4.14",
    "typescript": "^5.6.3",
    "vitest": "^2.1.3"
  }
}
```

Pin to the latest patches at the time of execution if newer minors exist — these are the floor versions.

- [ ] **Step 2: Run install**

```bash
cd apps/web && npm install
```

Expected: dependencies resolve without unmet-peer-deps errors blocking the install.

- [ ] **Step 3: Create configs**

`apps/web/tsconfig.json`:

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["dom", "dom.iterable", "esnext"],
    "allowJs": false,
    "skipLibCheck": true,
    "strict": true,
    "noEmit": true,
    "esModuleInterop": true,
    "module": "esnext",
    "moduleResolution": "bundler",
    "resolveJsonModule": true,
    "isolatedModules": true,
    "jsx": "preserve",
    "incremental": true,
    "plugins": [{ "name": "next" }],
    "paths": { "@/*": ["./src/*"] }
  },
  "include": ["next-env.d.ts", "src/**/*.ts", "src/**/*.tsx", ".next/types/**/*.ts"],
  "exclude": ["node_modules"]
}
```

`apps/web/postcss.config.js`:

```js
module.exports = {
  plugins: { tailwindcss: {}, autoprefixer: {} },
};
```

`apps/web/tailwind.config.ts`:

```ts
import type { Config } from "tailwindcss";

const config: Config = {
  darkMode: ["class"],
  content: ["./src/**/*.{ts,tsx}"],
  theme: {
    container: { center: true, padding: "1rem", screens: { "2xl": "1280px" } },
    extend: {
      colors: {
        border: "hsl(var(--border))",
        input: "hsl(var(--input))",
        ring: "hsl(var(--ring))",
        background: "hsl(var(--background))",
        foreground: "hsl(var(--foreground))",
        primary: { DEFAULT: "hsl(var(--primary))", foreground: "hsl(var(--primary-foreground))" },
        secondary: { DEFAULT: "hsl(var(--secondary))", foreground: "hsl(var(--secondary-foreground))" },
        muted: { DEFAULT: "hsl(var(--muted))", foreground: "hsl(var(--muted-foreground))" },
        accent: { DEFAULT: "hsl(var(--accent))", foreground: "hsl(var(--accent-foreground))" },
        destructive: { DEFAULT: "hsl(var(--destructive))", foreground: "hsl(var(--destructive-foreground))" },
        card: { DEFAULT: "hsl(var(--card))", foreground: "hsl(var(--card-foreground))" },
        popover: { DEFAULT: "hsl(var(--popover))", foreground: "hsl(var(--popover-foreground))" },
      },
      borderRadius: { lg: "0.75rem", md: "0.5rem", sm: "0.25rem" },
    },
  },
  plugins: [require("tailwindcss-animate")],
};

export default config;
```

`apps/web/next.config.mjs`:

```js
/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  experimental: { typedRoutes: false },
};
export default nextConfig;
```

`apps/web/src/app/globals.css`:

```css
@tailwind base;
@tailwind components;
@tailwind utilities;

@layer base {
  :root {
    --background: 0 0% 100%;
    --foreground: 222 47% 11%;
    --muted: 210 40% 96%;
    --muted-foreground: 215 16% 47%;
    --popover: 0 0% 100%;
    --popover-foreground: 222 47% 11%;
    --card: 0 0% 100%;
    --card-foreground: 222 47% 11%;
    --border: 214 32% 91%;
    --input: 214 32% 91%;
    --primary: 238 78% 56%;            /* indigo-600-ish */
    --primary-foreground: 0 0% 100%;
    --secondary: 210 40% 96%;
    --secondary-foreground: 222 47% 11%;
    --accent: 210 40% 96%;
    --accent-foreground: 222 47% 11%;
    --destructive: 0 84% 60%;
    --destructive-foreground: 0 0% 100%;
    --ring: 238 78% 56%;
    --radius: 0.75rem;
  }
  .dark {
    --background: 222 47% 11%;
    --foreground: 0 0% 98%;
    --muted: 217 33% 17%;
    --muted-foreground: 215 20% 65%;
    --popover: 222 47% 11%;
    --popover-foreground: 0 0% 98%;
    --card: 222 47% 11%;
    --card-foreground: 0 0% 98%;
    --border: 217 33% 17%;
    --input: 217 33% 17%;
    --primary: 238 78% 56%;
    --primary-foreground: 0 0% 100%;
    --secondary: 217 33% 17%;
    --secondary-foreground: 0 0% 98%;
    --accent: 217 33% 17%;
    --accent-foreground: 0 0% 98%;
    --destructive: 0 63% 31%;
    --destructive-foreground: 0 0% 98%;
    --ring: 238 78% 56%;
  }
  * { @apply border-border; }
  body { @apply bg-background text-foreground antialiased; }
}
```

`apps/web/src/lib/utils.ts`:

```ts
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
```

Update `apps/web/src/app/layout.tsx`:

```tsx
import type { ReactNode } from "react";
import "./globals.css";
import { Inter } from "next/font/google";

const inter = Inter({ subsets: ["latin"], variable: "--font-sans" });

export const metadata = {
  title: "jobfitengine.com",
  description: "Aggregated job listings across portals",
};

export default function RootLayout({
  children,
  modal,
}: {
  children: ReactNode;
  modal: ReactNode;
}) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className={`${inter.variable} font-sans min-h-screen flex flex-col`}>
        {children}
        {modal}
      </body>
    </html>
  );
}
```

- [ ] **Step 4: Smoke-test the dev server**

```bash
cd apps/web && npm run dev -- --port 3001
```

Expected: server boots and the existing placeholder home page renders without errors at `http://localhost:3001`. Kill the server after confirming.

- [ ] **Step 5: Commit**

```bash
git add apps/web/package.json apps/web/package-lock.json \
        apps/web/tsconfig.json apps/web/postcss.config.js \
        apps/web/tailwind.config.ts apps/web/next.config.mjs \
        apps/web/src/app/globals.css apps/web/src/app/layout.tsx \
        apps/web/src/lib/utils.ts
git commit -m "Web: pin Next/React/Tailwind, add deps and config for MVP frontend

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 9: Initialize shadcn/ui + generate primitives

**Files:**
- Create: `apps/web/components.json`
- Create: `apps/web/src/components/ui/*.tsx` (generated)

- [ ] **Step 1: Create components.json**

`apps/web/components.json`:

```json
{
  "$schema": "https://ui.shadcn.com/schema.json",
  "style": "new-york",
  "rsc": true,
  "tsx": true,
  "tailwind": {
    "config": "tailwind.config.ts",
    "css": "src/app/globals.css",
    "baseColor": "slate",
    "cssVariables": true,
    "prefix": ""
  },
  "aliases": {
    "components": "@/components",
    "utils": "@/lib/utils",
    "ui": "@/components/ui",
    "lib": "@/lib",
    "hooks": "@/hooks"
  },
  "iconLibrary": "lucide"
}
```

- [ ] **Step 2: Generate primitives**

```bash
cd apps/web && npx shadcn@latest add -y \
  button badge dialog sheet popover select skeleton tooltip \
  input label checkbox separator command
```

Expected: files appear under `apps/web/src/components/ui/`.

If the CLI prompts about overwriting `globals.css`, choose **No** — keep the version from Task 8.

- [ ] **Step 3: Verify build still passes**

```bash
cd apps/web && npx tsc --noEmit
```

Expected: zero errors.

- [ ] **Step 4: Commit**

```bash
git add apps/web/components.json apps/web/src/components/ui/
git commit -m "Web: initialize shadcn/ui and generate primitives

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 10: Vitest + Playwright configuration

**Files:**
- Create: `apps/web/vitest.config.ts`
- Create: `apps/web/playwright.config.ts`
- Create: `apps/web/tests/unit/setup.ts`

- [ ] **Step 1: vitest.config.ts**

```ts
import { defineConfig } from "vitest/config";
import path from "node:path";

export default defineConfig({
  test: {
    environment: "jsdom",
    setupFiles: ["./tests/unit/setup.ts"],
    include: ["tests/unit/**/*.test.{ts,tsx}"],
    globals: true,
  },
  resolve: {
    alias: { "@": path.resolve(__dirname, "src") },
  },
});
```

- [ ] **Step 2: tests/unit/setup.ts**

```ts
import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { cleanup } from "@testing-library/react";

afterEach(() => {
  cleanup();
});
```

- [ ] **Step 3: playwright.config.ts**

```ts
import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  fullyParallel: true,
  retries: 0,
  reporter: "list",
  use: {
    baseURL: process.env.E2E_BASE_URL || "http://localhost:3000",
    trace: "on-first-retry",
  },
  projects: [
    { name: "chromium-desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "chromium-mobile", use: { ...devices["Pixel 5"] } },
  ],
});
```

- [ ] **Step 4: Verify vitest runs (no tests yet)**

```bash
cd apps/web && npm test
```

Expected: vitest exits 0 with "No test files found" message.

- [ ] **Step 5: Commit**

```bash
git add apps/web/vitest.config.ts apps/web/playwright.config.ts \
        apps/web/tests/unit/setup.ts
git commit -m "Web: configure Vitest (unit) and Playwright (e2e)

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 11: API client + QueryClient + format helpers

**Files:**
- Create: `apps/web/src/lib/api-client.ts`
- Create: `apps/web/src/lib/query-client.ts`
- Create: `apps/web/src/lib/format.ts`
- Create: `apps/web/.env-example`
- Modify: `.env-example` (repo root)

- [ ] **Step 1: api-client.ts**

```ts
const BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

export async function apiFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${BASE_URL}${path}`, {
    ...init,
    headers: {
      Accept: "application/json",
      "Content-Type": "application/json",
      ...(init.headers ?? {}),
    },
    cache: "no-store",
  });
  if (!response.ok) {
    throw new ApiError(response.status, `${response.status} ${response.statusText}`);
  }
  return response.json() as Promise<T>;
}
```

- [ ] **Step 2: query-client.ts**

```ts
import { QueryClient } from "@tanstack/react-query";

export function makeQueryClient() {
  return new QueryClient({
    defaultOptions: {
      queries: { staleTime: 30_000, refetchOnWindowFocus: false, retry: 1 },
    },
  });
}
```

- [ ] **Step 3: format.ts**

```ts
export function formatSalary(
  min: string | number | null,
  max: string | number | null,
  currency: string | null,
  period: string | null,
): string | null {
  if (min == null && max == null) return null;
  const sym = currencySymbol(currency);
  const lo = min != null ? `${sym}${compact(Number(min))}` : "";
  const hi = max != null ? `${sym}${compact(Number(max))}` : "";
  const range = lo && hi ? `${lo} – ${hi}` : lo || hi;
  return period ? `${range} / ${periodShort(period)}` : range;
}

function compact(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (n >= 1_000) return `${Math.round(n / 1_000)}k`;
  return n.toString();
}

function currencySymbol(c: string | null): string {
  if (!c) return "";
  return ({ EUR: "€", USD: "$", GBP: "£", CAD: "CA$", CHF: "CHF " } as const)[c.toUpperCase()] ?? `${c} `;
}

function periodShort(p: string): string {
  return ({ yearly: "yr", monthly: "mo", weekly: "wk", daily: "d", hourly: "h" } as Record<string, string>)[p] ?? p;
}

export function relativeTime(iso: string | null): string | null {
  if (!iso) return null;
  const then = new Date(iso).getTime();
  const diff = Date.now() - then;
  const sec = Math.round(diff / 1000);
  if (sec < 60) return `${sec}s ago`;
  const min = Math.round(sec / 60);
  if (min < 60) return `${min}m ago`;
  const hr = Math.round(min / 60);
  if (hr < 24) return `${hr}h ago`;
  const days = Math.round(hr / 24);
  if (days < 30) return `${days}d ago`;
  const months = Math.round(days / 30);
  if (months < 12) return `${months}mo ago`;
  const years = Math.round(months / 12);
  return `${years}y ago`;
}
```

- [ ] **Step 4: Env example files**

`apps/web/.env-example`:

```
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

Append to repo-root `.env-example` (create if missing):

```
# Web app
NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
```

- [ ] **Step 5: Type-check**

```bash
cd apps/web && npx tsc --noEmit
```

Expected: clean.

- [ ] **Step 6: Commit**

```bash
git add apps/web/src/lib/api-client.ts apps/web/src/lib/query-client.ts \
        apps/web/src/lib/format.ts apps/web/.env-example .env-example
git commit -m "Web lib: api client, query client, formatting helpers

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 12: Static country list

**Files:**
- Create: `apps/web/src/lib/countries.ts`

- [ ] **Step 1: countries.ts**

```ts
export type Country = { code: string; name: string; flag: string };

export const COUNTRIES: readonly Country[] = [
  { code: "BE", name: "Belgium", flag: "🇧🇪" },
  { code: "FR", name: "France", flag: "🇫🇷" },
  { code: "DE", name: "Germany", flag: "🇩🇪" },
  { code: "NL", name: "Netherlands", flag: "🇳🇱" },
  { code: "ES", name: "Spain", flag: "🇪🇸" },
  { code: "PT", name: "Portugal", flag: "🇵🇹" },
  { code: "IT", name: "Italy", flag: "🇮🇹" },
  { code: "GB", name: "United Kingdom", flag: "🇬🇧" },
  { code: "IE", name: "Ireland", flag: "🇮🇪" },
  { code: "PL", name: "Poland", flag: "🇵🇱" },
  { code: "SE", name: "Sweden", flag: "🇸🇪" },
  { code: "NO", name: "Norway", flag: "🇳🇴" },
  { code: "FI", name: "Finland", flag: "🇫🇮" },
  { code: "DK", name: "Denmark", flag: "🇩🇰" },
  { code: "AT", name: "Austria", flag: "🇦🇹" },
  { code: "CH", name: "Switzerland", flag: "🇨🇭" },
  { code: "CZ", name: "Czechia", flag: "🇨🇿" },
  { code: "RO", name: "Romania", flag: "🇷🇴" },
  { code: "GR", name: "Greece", flag: "🇬🇷" },
  { code: "US", name: "United States", flag: "🇺🇸" },
  { code: "CA", name: "Canada", flag: "🇨🇦" },
  { code: "MX", name: "Mexico", flag: "🇲🇽" },
  { code: "BR", name: "Brazil", flag: "🇧🇷" },
  { code: "AR", name: "Argentina", flag: "🇦🇷" },
  { code: "IN", name: "India", flag: "🇮🇳" },
  { code: "JP", name: "Japan", flag: "🇯🇵" },
  { code: "SG", name: "Singapore", flag: "🇸🇬" },
  { code: "AU", name: "Australia", flag: "🇦🇺" },
  { code: "NZ", name: "New Zealand", flag: "🇳🇿" },
];

export function countryByCode(code: string | null | undefined): Country | undefined {
  if (!code) return undefined;
  return COUNTRIES.find((c) => c.code === code.toUpperCase());
}
```

- [ ] **Step 2: Commit**

```bash
git add apps/web/src/lib/countries.ts
git commit -m "Web lib: static country list with flags

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 13: Cluster API types and typed client (TDD)

**Files:**
- Create: `apps/web/src/features/jobs/api.ts`

- [ ] **Step 1: Create the types and client**

```ts
import { apiFetch } from "@/lib/api-client";

export type EmploymentType = "full_time" | "part_time" | "contract" | "internship" | "temporary" | "freelance" | "apprenticeship" | "seasonal";
export type Seniority = "intern" | "junior" | "mid" | "senior" | "lead" | "principal" | "staff" | "manager" | "director" | "executive";
export type RemotePolicy = "remote" | "hybrid" | "onsite";
export type ContractTerm = "permanent" | "fixed_term" | "apprenticeship" | "seasonal";
export type VisaSponsorship = "offered" | "not_offered";
export type EducationLevel = "none" | "high_school" | "associate" | "bachelor" | "master" | "phd";
export type SalaryPeriod = "yearly" | "monthly" | "weekly" | "daily" | "hourly";

export type ExcludeUnknownField =
  | "employment_type" | "seniority" | "remote_policy" | "contract_term"
  | "visa_sponsorship" | "education_min" | "salary" | "country" | "skills";

export type SortField = "posted_at" | "member_count" | "salary_min" | "created_at";
export type SortDirection = "asc" | "desc";

export interface ClusterFilters {
  employment_type?: EmploymentType[];
  seniority?: Seniority[];
  remote_policy?: RemotePolicy[];
  contract_term?: ContractTerm[];
  visa_sponsorship?: VisaSponsorship[];
  education_min?: EducationLevel;
  salary_min?: number;
  salary_max?: number;
  salary_currency?: string;
  salary_period?: SalaryPeriod;
  country_iso2?: string[];
  skills?: string[];
  skills_exclude?: string[];
  exclude_unknown?: ExcludeUnknownField[];
}

export interface ClusterSearchRequest {
  filters?: ClusterFilters;
  sort?: { field: SortField; direction: SortDirection };
  page?: { limit: number; offset: number };
}

export interface ClusterLocationSummary {
  country_iso2: string | null;
  city: string | null;
  is_primary: boolean;
}

export interface ClusterSourcePortalSummary {
  portal_id: string;
  portal_name: string;
  portal_icon_filename: string | null;
}

export interface ClusterSummary {
  id: string;
  title: string;
  member_count: number;
  posted_at: string | null;
  employment_type: EmploymentType | null;
  seniority: Seniority | null;
  remote_policy: RemotePolicy | null;
  salary_min: string | null;
  salary_max: string | null;
  salary_currency: string | null;
  salary_period: SalaryPeriod | null;
  locations: ClusterLocationSummary[];
  skills: string[] | null;
  source_portals: ClusterSourcePortalSummary[];
}

export interface ClusterSearchResponse {
  total: number;
  limit: number;
  offset: number;
  items: ClusterSummary[];
}

export interface ClusterMemberJob {
  job_id: string;
  canonical_url: string;
  portal_id: string;
  portal_name: string;
  portal_icon_filename: string | null;
}

export interface ClusterLocationDetail {
  country_iso2: string | null;
  region: string | null;
  city: string | null;
  raw_text: string;
  is_primary: boolean;
}

export interface ClusterLanguageDetail {
  language_iso639_1: string;
  level: string | null;
  requirement: string;
  raw_text: string;
}

export interface ClusterDetailResponse {
  id: string;
  title: string;
  description_markdown: string;
  description_plain: string | null;
  posted_at: string | null;
  valid_through: string | null;
  language_of_listing: string | null;
  employment_type: EmploymentType | null;
  contract_term: ContractTerm | null;
  seniority: Seniority | null;
  category: string | null;
  job_team: string | null;
  job_department: string | null;
  remote_policy: RemotePolicy | null;
  salary_min: string | null;
  salary_max: string | null;
  salary_currency: string | null;
  salary_period: SalaryPeriod | null;
  salary_equity: boolean | null;
  salary_commission: boolean | null;
  experience_min_years: string | null;
  experience_max_years: string | null;
  education_min: EducationLevel | null;
  skills: string[] | null;
  member_count: number;
  members: ClusterMemberJob[];
  locations: ClusterLocationDetail[];
  languages: ClusterLanguageDetail[];
  visa_sponsorship: VisaSponsorship | null;
  relocation_offered: boolean | null;
  created_at: string;
  updated_at: string;
}

export function searchClusters(req: ClusterSearchRequest): Promise<ClusterSearchResponse> {
  return apiFetch<ClusterSearchResponse>("/api/v1/clusters/search", {
    method: "POST",
    body: JSON.stringify(req),
  });
}

export function getCluster(id: string): Promise<ClusterDetailResponse> {
  return apiFetch<ClusterDetailResponse>(`/api/v1/clusters/${id}`);
}
```

(If any field name or extra field on the schema doesn't match, fix it here — the FastAPI `/openapi.json` is authoritative.)

- [ ] **Step 2: Type-check**

```bash
cd apps/web && npx tsc --noEmit
```

Expected: clean.

- [ ] **Step 3: Commit**

```bash
git add apps/web/src/features/jobs/api.ts
git commit -m "Web jobs: typed client for cluster search and detail endpoints

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 14: Filter schema with URL codec (TDD)

**Files:**
- Create: `apps/web/src/features/jobs/filter-schema.ts`
- Create: `apps/web/tests/unit/filter-schema.test.ts`

- [ ] **Step 1: Write failing tests**

`apps/web/tests/unit/filter-schema.test.ts`:

```ts
import { describe, it, expect } from "vitest";
import { parseSearchParams, toSearchParams, defaultState } from "@/features/jobs/filter-schema";

describe("filter-schema URL codec", () => {
  it("defaults to empty filters, newest sort, page 1", () => {
    const s = parseSearchParams(new URLSearchParams());
    expect(s).toEqual(defaultState);
  });

  it("round-trips employment_type and remote_policy", () => {
    const s = parseSearchParams(new URLSearchParams("employment_type=full_time,contract&remote_policy=remote"));
    expect(s.filters.employment_type).toEqual(["full_time", "contract"]);
    expect(s.filters.remote_policy).toEqual(["remote"]);
    expect(toSearchParams(s).toString()).toContain("employment_type=full_time%2Ccontract");
  });

  it("round-trips skills and skills_exclude", () => {
    const s = parseSearchParams(new URLSearchParams("skills=python,fastapi&skills_exclude=django"));
    expect(s.filters.skills).toEqual(["python", "fastapi"]);
    expect(s.filters.skills_exclude).toEqual(["django"]);
  });

  it("rejects overlapping skills/skills_exclude (case-insensitive)", () => {
    expect(() =>
      parseSearchParams(new URLSearchParams("skills=Python&skills_exclude=python")),
    ).toThrow(/overlap/i);
  });

  it("parses page number and clamps to 1+", () => {
    expect(parseSearchParams(new URLSearchParams("page=3")).page).toBe(3);
    expect(parseSearchParams(new URLSearchParams("page=0")).page).toBe(1);
    expect(parseSearchParams(new URLSearchParams("page=-2")).page).toBe(1);
  });

  it("parses sort field and direction", () => {
    const s = parseSearchParams(new URLSearchParams("sort=member_count.desc"));
    expect(s.sort).toEqual({ field: "member_count", direction: "desc" });
  });

  it("parses exclude_unknown list", () => {
    const s = parseSearchParams(new URLSearchParams("exclude_unknown=salary,seniority"));
    expect(s.filters.exclude_unknown).toEqual(["salary", "seniority"]);
  });

  it("omits defaults from serialized URL", () => {
    const s = defaultState;
    expect(toSearchParams(s).toString()).toBe("");
  });
});
```

- [ ] **Step 2: Run tests — fail**

```bash
cd apps/web && npm test
```

Expected: module not found.

- [ ] **Step 3: Implement filter-schema.ts**

```ts
import { z } from "zod";
import type {
  ClusterFilters, EmploymentType, Seniority, RemotePolicy, ContractTerm,
  VisaSponsorship, EducationLevel, SalaryPeriod, SortField, SortDirection,
  ExcludeUnknownField,
} from "./api";

const csv = (s: string | null) =>
  s ? s.split(",").map((v) => v.trim()).filter(Boolean) : undefined;

const EMPLOYMENT_TYPES: EmploymentType[] = ["full_time","part_time","contract","internship","temporary","freelance","apprenticeship","seasonal"];
const SENIORITIES: Seniority[] = ["intern","junior","mid","senior","lead","principal","staff","manager","director","executive"];
const REMOTE_POLICIES: RemotePolicy[] = ["remote","hybrid","onsite"];
const CONTRACT_TERMS: ContractTerm[] = ["permanent","fixed_term","apprenticeship","seasonal"];
const VISA: VisaSponsorship[] = ["offered","not_offered"];
const EDUCATION: EducationLevel[] = ["none","high_school","associate","bachelor","master","phd"];
const PERIODS: SalaryPeriod[] = ["yearly","monthly","weekly","daily","hourly"];
const EXCLUDE_UNKNOWN: ExcludeUnknownField[] = ["employment_type","seniority","remote_policy","contract_term","visa_sponsorship","education_min","salary","country","skills"];
const SORT_FIELDS: SortField[] = ["posted_at","member_count","salary_min","created_at"];

const filter = <T extends string>(allowed: readonly T[], vals: string[] | undefined): T[] | undefined => {
  if (!vals) return undefined;
  const ok = vals.filter((v): v is T => (allowed as readonly string[]).includes(v));
  return ok.length ? ok : undefined;
};

export type FilterState = {
  filters: ClusterFilters;
  sort: { field: SortField; direction: SortDirection };
  page: number;
};

export const defaultState: FilterState = {
  filters: {},
  sort: { field: "posted_at", direction: "desc" },
  page: 1,
};

export function parseSearchParams(sp: URLSearchParams): FilterState {
  const f: ClusterFilters = {};
  f.employment_type = filter(EMPLOYMENT_TYPES, csv(sp.get("employment_type")));
  f.seniority = filter(SENIORITIES, csv(sp.get("seniority")));
  f.remote_policy = filter(REMOTE_POLICIES, csv(sp.get("remote_policy")));
  f.contract_term = filter(CONTRACT_TERMS, csv(sp.get("contract_term")));
  f.visa_sponsorship = filter(VISA, csv(sp.get("visa_sponsorship")));
  const edu = sp.get("education_min");
  if (edu && (EDUCATION as string[]).includes(edu)) f.education_min = edu as EducationLevel;
  f.country_iso2 = csv(sp.get("country_iso2"))?.map((c) => c.toUpperCase());
  f.skills = csv(sp.get("skills"))?.map((s) => s.toLowerCase());
  f.skills_exclude = csv(sp.get("skills_exclude"))?.map((s) => s.toLowerCase());
  f.exclude_unknown = filter(EXCLUDE_UNKNOWN, csv(sp.get("exclude_unknown")));

  const min = sp.get("salary_min"); if (min) f.salary_min = Number(min);
  const max = sp.get("salary_max"); if (max) f.salary_max = Number(max);
  const cur = sp.get("salary_currency"); if (cur) f.salary_currency = cur.toUpperCase();
  const per = sp.get("salary_period");
  if (per && (PERIODS as string[]).includes(per)) f.salary_period = per as SalaryPeriod;

  if (f.skills && f.skills_exclude) {
    const inc = new Set(f.skills);
    const overlap = f.skills_exclude.filter((s) => inc.has(s));
    if (overlap.length) throw new Error(`skills/skills_exclude overlap: ${overlap.join(", ")}`);
  }

  const sortRaw = sp.get("sort") ?? "posted_at.desc";
  const [field, dir] = sortRaw.split(".") as [SortField, SortDirection];
  const sort = (SORT_FIELDS as string[]).includes(field) && (dir === "asc" || dir === "desc")
    ? { field, direction: dir }
    : defaultState.sort;

  const pageRaw = Number(sp.get("page"));
  const page = Number.isFinite(pageRaw) && pageRaw >= 1 ? Math.floor(pageRaw) : 1;

  // Drop undefined keys for stable equality.
  (Object.keys(f) as (keyof ClusterFilters)[]).forEach((k) => f[k] === undefined && delete f[k]);

  return { filters: f, sort, page };
}

export function toSearchParams(state: FilterState): URLSearchParams {
  const sp = new URLSearchParams();
  const f = state.filters;
  const setList = (key: string, val?: string[]) => val && val.length && sp.set(key, val.join(","));
  setList("employment_type", f.employment_type);
  setList("seniority", f.seniority);
  setList("remote_policy", f.remote_policy);
  setList("contract_term", f.contract_term);
  setList("visa_sponsorship", f.visa_sponsorship);
  setList("country_iso2", f.country_iso2);
  setList("skills", f.skills);
  setList("skills_exclude", f.skills_exclude);
  setList("exclude_unknown", f.exclude_unknown);
  if (f.education_min) sp.set("education_min", f.education_min);
  if (f.salary_min != null) sp.set("salary_min", String(f.salary_min));
  if (f.salary_max != null) sp.set("salary_max", String(f.salary_max));
  if (f.salary_currency) sp.set("salary_currency", f.salary_currency);
  if (f.salary_period) sp.set("salary_period", f.salary_period);
  if (state.sort.field !== "posted_at" || state.sort.direction !== "desc") {
    sp.set("sort", `${state.sort.field}.${state.sort.direction}`);
  }
  if (state.page !== 1) sp.set("page", String(state.page));
  return sp;
}

export function toApiRequest(state: FilterState, limit = 20) {
  return {
    filters: state.filters,
    sort: state.sort,
    page: { limit, offset: (state.page - 1) * limit },
  };
}
```

- [ ] **Step 4: Run tests — pass**

```bash
cd apps/web && npm test
```

Expected: 8 tests pass.

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/features/jobs/filter-schema.ts \
        apps/web/tests/unit/filter-schema.test.ts
git commit -m "Web jobs: filter schema with URL codec + overlap validation

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 15: Theme provider + Query providers

**Files:**
- Create: `apps/web/src/components/theme-provider.tsx`
- Create: `apps/web/src/app/providers.tsx`

- [ ] **Step 1: theme-provider.tsx**

```tsx
"use client";
import { ThemeProvider as NextThemesProvider, type ThemeProviderProps } from "next-themes";

export function ThemeProvider(props: ThemeProviderProps) {
  return <NextThemesProvider {...props} />;
}
```

- [ ] **Step 2: providers.tsx**

```tsx
"use client";
import { QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { makeQueryClient } from "@/lib/query-client";
import { ThemeProvider } from "@/components/theme-provider";

export function Providers({ children }: { children: ReactNode }) {
  const [queryClient] = useState(() => makeQueryClient());
  return (
    <ThemeProvider attribute="class" defaultTheme="light" enableSystem>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </ThemeProvider>
  );
}
```

- [ ] **Step 3: Wire providers into layout**

Edit `apps/web/src/app/layout.tsx` body to wrap children with `<Providers>`:

```tsx
import { Providers } from "./providers";
// ...inside body:
<Providers>
  {children}
  {modal}
</Providers>
```

- [ ] **Step 4: Type-check**

```bash
cd apps/web && npx tsc --noEmit
```

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/components/theme-provider.tsx \
        apps/web/src/app/providers.tsx \
        apps/web/src/app/layout.tsx
git commit -m "Web app: theme + query client providers

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 16: Layout primitives — Header, Footer, Container, StubContent

**Files:**
- Create: `apps/web/src/components/layout/container.tsx`
- Create: `apps/web/src/components/layout/header.tsx`
- Create: `apps/web/src/components/layout/footer.tsx`
- Create: `apps/web/src/components/stub-content.tsx`

- [ ] **Step 1: container.tsx**

```tsx
import { cn } from "@/lib/utils";
import type { ReactNode } from "react";

export function Container({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("mx-auto w-full max-w-6xl px-4 sm:px-6", className)}>{children}</div>;
}
```

- [ ] **Step 2: header.tsx**

```tsx
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTrigger } from "@/components/ui/sheet";
import { Container } from "./container";
import { Menu } from "lucide-react";

const NAV = [
  { href: "/about", label: "About" },
  { href: "/how-it-works", label: "How it works" },
  { href: "/faq", label: "FAQ" },
];

export function Header() {
  return (
    <header className="sticky top-0 z-40 border-b bg-background/95 backdrop-blur supports-[backdrop-filter]:bg-background/80">
      <Container className="flex h-14 items-center justify-between gap-4">
        <Link href="/" className="font-semibold text-base">
          jobfit<span className="text-primary">engine</span>
        </Link>
        <nav className="hidden md:flex items-center gap-6 text-sm">
          {NAV.map((n) => (
            <Link key={n.href} href={n.href} className="text-muted-foreground hover:text-foreground">
              {n.label}
            </Link>
          ))}
        </nav>
        <div className="hidden md:flex items-center gap-2">
          <Button asChild variant="ghost" size="sm"><Link href="/auth/sign-in">Sign in</Link></Button>
          <Button asChild size="sm"><Link href="/auth/sign-up">Sign up</Link></Button>
        </div>
        <Sheet>
          <SheetTrigger asChild className="md:hidden">
            <Button variant="ghost" size="icon" aria-label="Open menu"><Menu className="h-5 w-5" /></Button>
          </SheetTrigger>
          <SheetContent side="right">
            <nav className="flex flex-col gap-3 mt-6 text-base">
              {NAV.map((n) => <Link key={n.href} href={n.href}>{n.label}</Link>)}
              <hr className="my-2" />
              <Link href="/auth/sign-in">Sign in</Link>
              <Link href="/auth/sign-up">Sign up</Link>
            </nav>
          </SheetContent>
        </Sheet>
      </Container>
    </header>
  );
}
```

- [ ] **Step 3: footer.tsx**

```tsx
import Link from "next/link";
import { Container } from "./container";

const PRODUCT = [
  ["About", "/about"], ["How it works", "/how-it-works"], ["FAQ", "/faq"], ["For employers", "/for-employers"],
] as const;
const LEGAL = [
  ["Privacy", "/privacy"], ["Terms", "/terms"], ["Cookies", "/cookies"], ["Contact", "/contact"],
] as const;

export function Footer() {
  return (
    <footer className="border-t mt-12 py-8 text-sm text-muted-foreground">
      <Container className="grid gap-8 sm:grid-cols-2 lg:grid-cols-3">
        <Column title="Product" links={PRODUCT} />
        <Column title="Legal" links={LEGAL} />
        <div>
          <h4 className="font-semibold text-foreground mb-3">jobfitengine</h4>
          <p>Aggregated job listings across portals.</p>
          <p className="mt-4">© {new Date().getFullYear()} jobfitengine</p>
        </div>
      </Container>
    </footer>
  );
}

function Column({ title, links }: { title: string; links: readonly (readonly [string, string])[] }) {
  return (
    <div>
      <h4 className="font-semibold text-foreground mb-3">{title}</h4>
      <ul className="space-y-2">
        {links.map(([label, href]) => (
          <li key={href}><Link href={href} className="hover:text-foreground">{label}</Link></li>
        ))}
      </ul>
    </div>
  );
}
```

- [ ] **Step 4: stub-content.tsx**

```tsx
import { Container } from "./layout/container";
import { Header } from "./layout/header";
import { Footer } from "./layout/footer";

export function StubContent({ title, body }: { title: string; body: string }) {
  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="py-12 max-w-2xl">
          <h1 className="text-2xl font-semibold mb-4">{title}</h1>
          <p className="text-muted-foreground">{body}</p>
        </Container>
      </main>
      <Footer />
    </>
  );
}
```

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/components/layout/ apps/web/src/components/stub-content.tsx
git commit -m "Web layout: header, footer, container, stub-content primitives

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 17: PortalIcon component with monogram fallback (TDD)

**Files:**
- Create: `apps/web/src/features/jobs/components/portal-icon.tsx`
- Create: `apps/web/tests/unit/portal-icon.test.tsx`

- [ ] **Step 1: Write failing tests**

```tsx
import { describe, it, expect } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import { PortalIcon } from "@/features/jobs/components/portal-icon";

describe("<PortalIcon>", () => {
  it("renders an <img> when filename is provided", () => {
    render(<PortalIcon filename="lever.svg" portalId="lever" portalName="Lever board" />);
    const img = screen.getByRole("img");
    expect(img).toHaveAttribute("src", "/portal-icons/lever.svg");
    expect(img).toHaveAttribute("alt", "Lever board");
  });

  it("renders monogram when filename is null", () => {
    render(<PortalIcon filename={null} portalId="ashby" portalName="Ashby" />);
    expect(screen.getByLabelText("Ashby")).toHaveTextContent("AS");
  });

  it("computes monogram as first two characters, uppercased, of portal name", () => {
    render(<PortalIcon filename={null} portalId="workew" portalName="workew" />);
    expect(screen.getByLabelText("workew")).toHaveTextContent("WO");
  });

  it("falls back to monogram when the image errors", () => {
    render(<PortalIcon filename="missing.svg" portalId="x" portalName="Lever" />);
    fireEvent.error(screen.getByRole("img"));
    expect(screen.getByLabelText("Lever")).toHaveTextContent("LE");
  });
});
```

- [ ] **Step 2: Run — fail**

```bash
cd apps/web && npm test -- portal-icon
```

Expected: module not found.

- [ ] **Step 3: Implement**

```tsx
"use client";
import { useState } from "react";
import { cn } from "@/lib/utils";

const PALETTE = [
  "bg-slate-200 text-slate-800",
  "bg-amber-200 text-amber-900",
  "bg-emerald-200 text-emerald-900",
  "bg-sky-200 text-sky-900",
  "bg-rose-200 text-rose-900",
  "bg-violet-200 text-violet-900",
  "bg-lime-200 text-lime-900",
  "bg-orange-200 text-orange-900",
];

function hashIndex(input: string, mod: number): number {
  let h = 0;
  for (let i = 0; i < input.length; i++) h = (h * 31 + input.charCodeAt(i)) | 0;
  return Math.abs(h) % mod;
}

export function PortalIcon({
  filename, portalId, portalName, size = 28, className,
}: {
  filename: string | null;
  portalId: string;
  portalName: string;
  size?: number;
  className?: string;
}) {
  const [failed, setFailed] = useState(false);
  const px = `${size}px`;
  const monogram = portalName.slice(0, 2).toUpperCase();
  const palette = PALETTE[hashIndex(portalId, PALETTE.length)];

  if (!filename || failed) {
    return (
      <span
        aria-label={portalName}
        title={portalName}
        className={cn(
          "inline-flex items-center justify-center rounded-full font-semibold text-[10px] border-2 border-white",
          palette,
          className,
        )}
        style={{ width: px, height: px }}
      >
        {monogram}
      </span>
    );
  }
  return (
    <img
      src={`/portal-icons/${filename}`}
      alt={portalName}
      title={portalName}
      width={size}
      height={size}
      onError={() => setFailed(true)}
      className={cn("rounded-full bg-white border-2 border-white object-cover", className)}
    />
  );
}
```

- [ ] **Step 4: Run — pass**

```bash
cd apps/web && npm test -- portal-icon
```

Expected: 4 tests pass.

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/features/jobs/components/portal-icon.tsx \
        apps/web/tests/unit/portal-icon.test.tsx
git commit -m "Web: PortalIcon with monogram fallback on null/error

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 18: ClusterRow component (TDD)

**Files:**
- Create: `apps/web/src/features/jobs/components/cluster-row.tsx`
- Create: `apps/web/tests/unit/cluster-row.test.tsx`

- [ ] **Step 1: Write failing tests**

```tsx
import { describe, it, expect } from "vitest";
import { render, screen, within } from "@testing-library/react";
import { ClusterRow } from "@/features/jobs/components/cluster-row";

const base = {
  id: "id-1",
  title: "Senior Backend Engineer",
  member_count: 3,
  posted_at: new Date(Date.now() - 2 * 86400 * 1000).toISOString(),
  employment_type: "full_time",
  seniority: "senior",
  remote_policy: "remote",
  salary_min: "70000",
  salary_max: "95000",
  salary_currency: "EUR",
  salary_period: "yearly",
  locations: [{ country_iso2: "BE", city: "Brussels", is_primary: true }],
  skills: ["python"],
  source_portals: [
    { portal_id: "lever", portal_name: "Lever", portal_icon_filename: "lever.svg" },
    { portal_id: "ashby", portal_name: "Ashby", portal_icon_filename: "ashby.svg" },
  ],
};

describe("<ClusterRow>", () => {
  it("renders title and salary", () => {
    render(<ClusterRow data={base} />);
    expect(screen.getByText("Senior Backend Engineer")).toBeInTheDocument();
    expect(screen.getByText(/€70k.*€95k.*yr/)).toBeInTheDocument();
  });

  it("renders only non-null chips", () => {
    render(<ClusterRow data={{ ...base, seniority: null }} />);
    expect(screen.queryByText(/senior/i)).not.toBeInTheDocument();
  });

  it("renders source count and relative posted", () => {
    render(<ClusterRow data={base} />);
    expect(screen.getByText(/3 sources/)).toBeInTheDocument();
    expect(screen.getByText(/2d ago/)).toBeInTheDocument();
  });

  it("renders +N overflow when member_count exceeds 3", () => {
    const extra = {
      ...base,
      member_count: 6,
      source_portals: [
        ...base.source_portals,
        { portal_id: "a", portal_name: "A", portal_icon_filename: null },
        { portal_id: "b", portal_name: "B", portal_icon_filename: null },
        { portal_id: "c", portal_name: "C", portal_icon_filename: null },
      ],
    };
    render(<ClusterRow data={extra} />);
    expect(screen.getByLabelText(/3 more sources/i)).toHaveTextContent("+3");
  });

  it("links to /jobs/[id]", () => {
    render(<ClusterRow data={base} />);
    const link = screen.getByRole("link");
    expect(link).toHaveAttribute("href", "/jobs/id-1");
  });
});
```

Note: the API returns `source_portals` capped at 5 entries per `ClusterSummary` (Task 4b). The row shows the first 3 icons and uses `member_count - 3` for the overflow badge — `member_count` is the real total, `source_portals` is just the preview list.

- [ ] **Step 2: Run — fail**

```bash
cd apps/web && npm test -- cluster-row
```

- [ ] **Step 3: Implement**

```tsx
import Link from "next/link";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import { PortalIcon } from "./portal-icon";
import { formatSalary, relativeTime } from "@/lib/format";
import { countryByCode } from "@/lib/countries";
import type { ClusterSummary } from "../api";

export function ClusterRow({ data }: { data: ClusterSummary }) {
  const portals = data.source_portals ?? [];
  const visible = portals.slice(0, 3);
  const overflow = Math.max(0, data.member_count - visible.length);
  const primaryLoc = data.locations.find((l) => l.is_primary) ?? data.locations[0];
  const country = primaryLoc ? countryByCode(primaryLoc.country_iso2 ?? undefined) : undefined;
  const salary = formatSalary(data.salary_min, data.salary_max, data.salary_currency, data.salary_period);
  const posted = relativeTime(data.posted_at);

  return (
    <Link
      href={`/jobs/${data.id}`}
      className={cn(
        "block rounded-lg border bg-card p-4 sm:p-5 transition-shadow",
        "hover:shadow-md hover:border-primary/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
      )}
    >
      <div className="grid gap-3 sm:grid-cols-[auto_1fr_auto] items-start">
        <div className="flex items-center">
          {visible.map((p, i) => (
            <span key={p.portal_id} className="-ml-2 first:ml-0">
              <PortalIcon filename={p.portal_icon_filename} portalId={p.portal_id} portalName={p.portal_name} />
            </span>
          ))}
          {overflow > 0 && (
            <span
              aria-label={`${overflow} more sources`}
              className="-ml-2 inline-flex items-center justify-center rounded-full bg-muted text-muted-foreground text-[10px] font-semibold border-2 border-white"
              style={{ width: 28, height: 28 }}
            >
              +{overflow}
            </span>
          )}
        </div>
        <div className="min-w-0">
          <p className="font-semibold truncate">{data.title}</p>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {data.employment_type && <Badge variant="secondary">{labelEmployment(data.employment_type)}</Badge>}
            {data.remote_policy && <Badge variant="secondary">{labelRemote(data.remote_policy)}</Badge>}
            {data.seniority && <Badge variant="secondary">{labelSeniority(data.seniority)}</Badge>}
            {country && <Badge variant="secondary">{country.flag} {country.code}</Badge>}
          </div>
        </div>
        <div className="text-right sm:text-right text-sm">
          {salary && <p className="font-semibold">{salary}</p>}
          <p className="text-muted-foreground text-xs">
            {data.member_count} source{data.member_count === 1 ? "" : "s"}
            {posted ? ` · ${posted}` : ""}
          </p>
        </div>
      </div>
    </Link>
  );
}

function labelEmployment(v: string) { return v.replace("_", "-"); }
function labelRemote(v: string) { return v.charAt(0).toUpperCase() + v.slice(1); }
function labelSeniority(v: string) { return v.charAt(0).toUpperCase() + v.slice(1); }
```

- [ ] **Step 4: Run — pass**

```bash
cd apps/web && npm test -- cluster-row
```

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/features/jobs/components/cluster-row.tsx \
        apps/web/tests/unit/cluster-row.test.tsx
git commit -m "Web jobs: ClusterRow with portal-icon stack and overflow

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 19: PaginationBar (TDD)

**Files:**
- Create: `apps/web/src/features/jobs/components/pagination-bar.tsx`
- Create: `apps/web/tests/unit/pagination-bar.test.tsx`

- [ ] **Step 1: Write failing tests**

```tsx
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { PaginationBar, computePageItems } from "@/features/jobs/components/pagination-bar";

describe("computePageItems", () => {
  it("returns 1..n when n <= 7", () => {
    expect(computePageItems(1, 5)).toEqual([1, 2, 3, 4, 5]);
  });
  it("ellipses on the right when current is near start", () => {
    expect(computePageItems(2, 10)).toEqual([1, 2, 3, 4, "…", 10]);
  });
  it("ellipses on the left when current is near end", () => {
    expect(computePageItems(9, 10)).toEqual([1, "…", 7, 8, 9, 10]);
  });
  it("ellipses both sides when current is middle", () => {
    expect(computePageItems(5, 10)).toEqual([1, "…", 4, 5, 6, "…", 10]);
  });
});

describe("<PaginationBar>", () => {
  it("disables first/prev on page 1", () => {
    render(<PaginationBar current={1} total={5} onChange={() => {}} />);
    expect(screen.getByRole("button", { name: /first/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /prev/i })).toBeDisabled();
  });
  it("disables next/last on last page", () => {
    render(<PaginationBar current={5} total={5} onChange={() => {}} />);
    expect(screen.getByRole("button", { name: /next/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /last/i })).toBeDisabled();
  });
  it("renders compact form on mobile prop", () => {
    render(<PaginationBar current={3} total={12} onChange={() => {}} compact />);
    expect(screen.getByText("3 / 12")).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run — fail**

- [ ] **Step 3: Implement**

```tsx
"use client";
import { Button } from "@/components/ui/button";
import { ChevronFirst, ChevronLast, ChevronLeft, ChevronRight } from "lucide-react";
import { cn } from "@/lib/utils";

export function computePageItems(current: number, total: number): (number | "…")[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
  const items: (number | "…")[] = [];
  const near = Math.abs;
  const min = 1, max = total;
  const left = Math.max(min, current - 1);
  const right = Math.min(max, current + 1);

  items.push(min);
  if (left > min + 1) items.push("…"); else if (left > min) items.push(min + 1);
  for (let i = Math.max(left, min + 2); i <= Math.min(right, max - 2); i++) items.push(i);
  if (right < max - 1) items.push("…"); else if (right < max) items.push(max - 1);
  items.push(max);
  // Deduplicate edge artifacts:
  return items.filter((v, i, a) => a.indexOf(v) === i);
}

export function PaginationBar({
  current, total, onChange, compact,
}: {
  current: number;
  total: number;
  onChange: (p: number) => void;
  compact?: boolean;
}) {
  if (total <= 1) return null;
  if (compact) {
    return (
      <div className="flex items-center justify-center gap-3 py-4">
        <Button variant="outline" size="icon" aria-label="prev page" disabled={current === 1} onClick={() => onChange(current - 1)}><ChevronLeft /></Button>
        <span className="text-sm">{current} / {total}</span>
        <Button variant="outline" size="icon" aria-label="next page" disabled={current === total} onClick={() => onChange(current + 1)}><ChevronRight /></Button>
      </div>
    );
  }
  const items = computePageItems(current, total);
  return (
    <div className="flex items-center justify-center gap-1 py-6">
      <Button variant="outline" size="icon" aria-label="first" disabled={current === 1} onClick={() => onChange(1)}><ChevronFirst /></Button>
      <Button variant="outline" size="icon" aria-label="prev" disabled={current === 1} onClick={() => onChange(current - 1)}><ChevronLeft /></Button>
      {items.map((it, idx) =>
        it === "…" ? (
          <span key={`e-${idx}`} className="px-2 text-muted-foreground">…</span>
        ) : (
          <Button
            key={it}
            size="sm"
            variant={it === current ? "default" : "ghost"}
            aria-current={it === current ? "page" : undefined}
            onClick={() => onChange(it)}
            className={cn("min-w-9")}
          >
            {it}
          </Button>
        ),
      )}
      <Button variant="outline" size="icon" aria-label="next" disabled={current === total} onClick={() => onChange(current + 1)}><ChevronRight /></Button>
      <Button variant="outline" size="icon" aria-label="last" disabled={current === total} onClick={() => onChange(total)}><ChevronLast /></Button>
    </div>
  );
}
```

- [ ] **Step 4: Run — pass**

```bash
cd apps/web && npm test -- pagination-bar
```

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/features/jobs/components/pagination-bar.tsx \
        apps/web/tests/unit/pagination-bar.test.tsx
git commit -m "Web jobs: PaginationBar with first/prev/numbers/next/last + compact mobile

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 20: PrimaryFilterBar

**Files:**
- Create: `apps/web/src/features/jobs/components/primary-filter-bar.tsx`

- [ ] **Step 1: Implement**

```tsx
"use client";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Badge } from "@/components/ui/badge";
import { COUNTRIES } from "@/lib/countries";
import { ChevronDown, SlidersHorizontal } from "lucide-react";
import type { FilterState } from "../filter-schema";
import type { EmploymentType, RemotePolicy, Seniority, SortField, SortDirection } from "../api";

const EMPLOYMENT: { value: EmploymentType; label: string }[] = [
  { value: "full_time", label: "Full-time" },
  { value: "part_time", label: "Part-time" },
  { value: "contract", label: "Contract" },
  { value: "internship", label: "Internship" },
  { value: "freelance", label: "Freelance" },
  { value: "temporary", label: "Temporary" },
  { value: "apprenticeship", label: "Apprenticeship" },
  { value: "seasonal", label: "Seasonal" },
];
const REMOTE: { value: RemotePolicy; label: string }[] = [
  { value: "remote", label: "Remote" },
  { value: "hybrid", label: "Hybrid" },
  { value: "onsite", label: "Onsite" },
];
const SENIORITY: { value: Seniority; label: string }[] = [
  { value: "intern", label: "Intern" }, { value: "junior", label: "Junior" }, { value: "mid", label: "Mid" },
  { value: "senior", label: "Senior" }, { value: "lead", label: "Lead" }, { value: "principal", label: "Principal" },
  { value: "staff", label: "Staff" }, { value: "manager", label: "Manager" }, { value: "director", label: "Director" }, { value: "executive", label: "Executive" },
];

const SORTS: { value: `${SortField}.${SortDirection}`; label: string }[] = [
  { value: "posted_at.desc", label: "Newest" },
  { value: "member_count.desc", label: "Most sources" },
  { value: "salary_min.desc", label: "Highest salary" },
];

export function PrimaryFilterBar({
  state, advancedCount, onChange, onOpenAdvanced,
}: {
  state: FilterState;
  advancedCount: number;
  onChange: (next: FilterState) => void;
  onOpenAdvanced: () => void;
}) {
  const setFilter = <K extends keyof FilterState["filters"]>(key: K, value: FilterState["filters"][K]) => {
    const filters = { ...state.filters, [key]: value };
    if (!value || (Array.isArray(value) && value.length === 0)) delete filters[key];
    onChange({ ...state, filters, page: 1 });
  };

  return (
    <div className="sticky top-14 z-30 border-b bg-background/95 backdrop-blur">
      <div className="mx-auto max-w-6xl px-4 sm:px-6 flex items-center gap-2 h-14 overflow-x-auto">
        <MultiSelect label="Employment" options={EMPLOYMENT} value={state.filters.employment_type ?? []}
          onChange={(v) => setFilter("employment_type", v.length ? v as EmploymentType[] : undefined)} />
        <MultiSelect label="Remote" options={REMOTE} value={state.filters.remote_policy ?? []}
          onChange={(v) => setFilter("remote_policy", v.length ? v as RemotePolicy[] : undefined)} />
        <MultiSelect label="Country" options={COUNTRIES.map((c) => ({ value: c.code, label: `${c.flag} ${c.name}` }))}
          value={state.filters.country_iso2 ?? []}
          onChange={(v) => setFilter("country_iso2", v.length ? v : undefined)} />
        <MultiSelect label="Seniority" options={SENIORITY} value={state.filters.seniority ?? []}
          onChange={(v) => setFilter("seniority", v.length ? v as Seniority[] : undefined)} />
        <Button variant="outline" size="sm" onClick={onOpenAdvanced} className="ml-2">
          <SlidersHorizontal className="h-4 w-4 mr-2" /> More filters
          {advancedCount > 0 && <Badge variant="secondary" className="ml-2">{advancedCount}</Badge>}
        </Button>
        <div className="ml-auto">
          <Select value={`${state.sort.field}.${state.sort.direction}`}
            onValueChange={(v) => {
              const [field, direction] = v.split(".") as [SortField, SortDirection];
              onChange({ ...state, sort: { field, direction } });
            }}>
            <SelectTrigger className="w-[170px]"><SelectValue /></SelectTrigger>
            <SelectContent>
              {SORTS.map((s) => <SelectItem key={s.value} value={s.value}>{s.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      </div>
    </div>
  );
}

function MultiSelect({
  label, options, value, onChange,
}: {
  label: string;
  options: { value: string; label: string }[];
  value: string[];
  onChange: (v: string[]) => void;
}) {
  const toggle = (v: string) =>
    onChange(value.includes(v) ? value.filter((x) => x !== v) : [...value, v]);
  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="outline" size="sm" className="whitespace-nowrap">
          {label}{value.length > 0 ? ` (${value.length})` : ""} <ChevronDown className="ml-1 h-3 w-3" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-64 p-2 max-h-72 overflow-auto" align="start">
        <div className="grid gap-1">
          {options.map((o) => {
            const active = value.includes(o.value);
            return (
              <button
                key={o.value}
                type="button"
                role="checkbox"
                aria-checked={active}
                onClick={() => toggle(o.value)}
                className={`text-left text-sm rounded px-2 py-1.5 hover:bg-accent ${active ? "bg-accent font-medium" : ""}`}
              >
                {o.label}
              </button>
            );
          })}
        </div>
      </PopoverContent>
    </Popover>
  );
}
```

- [ ] **Step 2: Type-check + manual smoke**

```bash
cd apps/web && npx tsc --noEmit
```

- [ ] **Step 3: Commit**

```bash
git add apps/web/src/features/jobs/components/primary-filter-bar.tsx
git commit -m "Web jobs: PrimaryFilterBar with 4 multi-selects + sort + advanced trigger

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 21: AdvancedFiltersSheet — structure + must-have/must-not skills + exclude-unknown

**Files:**
- Create: `apps/web/src/features/jobs/components/advanced-filters-sheet.tsx`

- [ ] **Step 1: Implement**

This is the largest single component. Key behaviour: buffered local state, Apply commits to URL state, Clear all resets the buffer, Esc/close warns on dirty buffer.

```tsx
"use client";
import { Sheet, SheetContent, SheetHeader, SheetTitle, SheetFooter } from "@/components/ui/sheet";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Separator } from "@/components/ui/separator";
import { Badge } from "@/components/ui/badge";
import { useEffect, useMemo, useState } from "react";
import { COUNTRIES } from "@/lib/countries";
import { X } from "lucide-react";
import type { FilterState } from "../filter-schema";
import type {
  EmploymentType, Seniority, ContractTerm, VisaSponsorship, EducationLevel,
  RemotePolicy, SalaryPeriod, ExcludeUnknownField,
} from "../api";

const CONTRACT: { value: ContractTerm; label: string }[] = [
  { value: "permanent", label: "Permanent" }, { value: "fixed_term", label: "Fixed term" },
  { value: "apprenticeship", label: "Apprenticeship" }, { value: "seasonal", label: "Seasonal" },
];
const VISA: { value: VisaSponsorship; label: string }[] = [
  { value: "offered", label: "Offered" }, { value: "not_offered", label: "Not offered" },
];
const EDU: EducationLevel[] = ["high_school", "associate", "bachelor", "master", "phd"];
const CURR = ["EUR", "USD", "GBP", "CAD", "CHF", "AUD", "JPY"];
const PERIODS: SalaryPeriod[] = ["yearly", "monthly", "weekly", "daily", "hourly"];

export function AdvancedFiltersSheet({
  open, state, onOpenChange, onApply,
}: {
  open: boolean;
  state: FilterState;
  onOpenChange: (v: boolean) => void;
  onApply: (next: FilterState) => void;
}) {
  const [buf, setBuf] = useState<FilterState>(state);
  useEffect(() => { if (open) setBuf(state); }, [open, state]);

  const dirty = useMemo(() => JSON.stringify(buf) !== JSON.stringify(state), [buf, state]);
  const setF = <K extends keyof FilterState["filters"]>(k: K, v: FilterState["filters"][K]) => {
    const filters = { ...buf.filters };
    if (v == null || (Array.isArray(v) && v.length === 0)) delete filters[k];
    else (filters as any)[k] = v;
    setBuf({ ...buf, filters });
  };
  const toggleEnum = <T extends string>(k: keyof FilterState["filters"], val: T) => {
    const cur = ((buf.filters as any)[k] as T[] | undefined) ?? [];
    const next = cur.includes(val) ? cur.filter((x) => x !== val) : [...cur, val];
    setF(k as any, next.length ? (next as any) : (undefined as any));
  };
  const toggleExcludeUnknown = (k: ExcludeUnknownField, checked: boolean) => {
    const cur = buf.filters.exclude_unknown ?? [];
    const next = checked ? Array.from(new Set([...cur, k])) : cur.filter((x) => x !== k);
    setF("exclude_unknown", next.length ? next : undefined);
  };
  const hasValueFor = (k: ExcludeUnknownField): boolean => {
    const f = buf.filters;
    switch (k) {
      case "employment_type": return !!f.employment_type?.length;
      case "seniority": return !!f.seniority?.length;
      case "remote_policy": return !!f.remote_policy?.length;
      case "contract_term": return !!f.contract_term?.length;
      case "visa_sponsorship": return !!f.visa_sponsorship?.length;
      case "education_min": return !!f.education_min;
      case "salary": return f.salary_min != null || f.salary_max != null;
      case "country": return !!f.country_iso2?.length;
      case "skills": return !!f.skills?.length;
    }
  };

  return (
    <Sheet
      open={open}
      onOpenChange={(v) => {
        if (!v && dirty && !confirm("Discard unsaved filter changes?")) return;
        onOpenChange(v);
      }}
    >
      <SheetContent className="w-full sm:max-w-md p-0 flex flex-col" side="right">
        <SheetHeader className="px-6 py-4 border-b">
          <SheetTitle>More filters</SheetTitle>
        </SheetHeader>
        <div className="flex-1 overflow-auto px-6 py-4 space-y-6">
          <Group title="Contract term">
            <ChipGroup
              options={CONTRACT}
              value={buf.filters.contract_term ?? []}
              onToggle={(v) => toggleEnum("contract_term", v as ContractTerm)}
            />
            <ExcludeUnknownCheckbox
              field="contract_term"
              buf={buf}
              hasValue={hasValueFor("contract_term")}
              onToggle={toggleExcludeUnknown}
            />
          </Group>

          <Group title="Visa sponsorship">
            <ChipGroup
              options={VISA}
              value={buf.filters.visa_sponsorship ?? []}
              onToggle={(v) => toggleEnum("visa_sponsorship", v as VisaSponsorship)}
            />
            <ExcludeUnknownCheckbox
              field="visa_sponsorship"
              buf={buf}
              hasValue={hasValueFor("visa_sponsorship")}
              onToggle={toggleExcludeUnknown}
            />
          </Group>

          <Group title="Education (minimum)">
            <ChipGroup
              options={EDU.map((e) => ({ value: e, label: e.replace("_", " ").replace(/\b\w/g, (c) => c.toUpperCase()) }))}
              value={buf.filters.education_min ? [buf.filters.education_min] : []}
              onToggle={(v) => setF("education_min", buf.filters.education_min === v ? undefined : (v as EducationLevel))}
              single
            />
            <ExcludeUnknownCheckbox
              field="education_min"
              buf={buf}
              hasValue={hasValueFor("education_min")}
              onToggle={toggleExcludeUnknown}
            />
          </Group>

          <Group title="Compensation">
            <div className="grid grid-cols-2 gap-3 mb-3">
              <div>
                <Label>Currency</Label>
                <Select value={buf.filters.salary_currency ?? ""} onValueChange={(v) => setF("salary_currency", v || undefined)}>
                  <SelectTrigger><SelectValue placeholder="—" /></SelectTrigger>
                  <SelectContent>{CURR.map((c) => <SelectItem key={c} value={c}>{c}</SelectItem>)}</SelectContent>
                </Select>
              </div>
              <div>
                <Label>Period</Label>
                <Select value={buf.filters.salary_period ?? ""} onValueChange={(v) => setF("salary_period", (v || undefined) as SalaryPeriod | undefined)}>
                  <SelectTrigger><SelectValue placeholder="—" /></SelectTrigger>
                  <SelectContent>{PERIODS.map((p) => <SelectItem key={p} value={p}>{p}</SelectItem>)}</SelectContent>
                </Select>
              </div>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <Label>Min</Label>
                <Input type="number" inputMode="numeric" disabled={!buf.filters.salary_currency || !buf.filters.salary_period}
                  value={buf.filters.salary_min ?? ""} onChange={(e) => setF("salary_min", e.target.value ? Number(e.target.value) : undefined)} />
              </div>
              <div>
                <Label>Max</Label>
                <Input type="number" inputMode="numeric" disabled={!buf.filters.salary_currency || !buf.filters.salary_period}
                  value={buf.filters.salary_max ?? ""} onChange={(e) => setF("salary_max", e.target.value ? Number(e.target.value) : undefined)} />
              </div>
            </div>
            {(!buf.filters.salary_currency || !buf.filters.salary_period) && (
              <p className="mt-2 text-xs text-muted-foreground">Set currency and period to apply salary filters.</p>
            )}
            <ExcludeUnknownCheckbox
              field="salary"
              buf={buf}
              hasValue={hasValueFor("salary")}
              onToggle={toggleExcludeUnknown}
            />
          </Group>

          <Group title="Skills — must have">
            <TagInput value={buf.filters.skills ?? []} onChange={(v) => setF("skills", v.length ? v : undefined)} placeholder="e.g. python" />
          </Group>
          <Group title="Skills — must not have">
            <TagInput tone="danger" value={buf.filters.skills_exclude ?? []} onChange={(v) => setF("skills_exclude", v.length ? v : undefined)} placeholder="e.g. salesforce" />
            <ExcludeUnknownCheckbox
              field="skills"
              buf={buf}
              hasValue={hasValueFor("skills")}
              onToggle={toggleExcludeUnknown}
              label="Exclude clusters with no skills"
            />
          </Group>
        </div>
        <SheetFooter className="border-t px-6 py-4 flex items-center justify-between">
          <Button variant="ghost" onClick={() => setBuf({ filters: {}, sort: buf.sort, page: 1 })}>Clear all</Button>
          <Button onClick={() => onApply({ ...buf, page: 1 })}>Apply</Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}

function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="text-sm font-semibold mb-2">{title}</h3>
      <div>{children}</div>
      <Separator className="mt-4" />
    </section>
  );
}

function ChipGroup<T extends string>({
  options, value, onToggle, single,
}: {
  options: { value: T; label: string }[];
  value: T[];
  onToggle: (v: T) => void;
  single?: boolean;
}) {
  return (
    <div role="group" className="flex flex-wrap gap-2">
      {options.map((o) => {
        const active = value.includes(o.value);
        return (
          <button
            key={o.value}
            type="button"
            aria-pressed={active}
            onClick={() => onToggle(o.value)}
            className={`px-2.5 py-1 rounded-full border text-xs ${active ? "bg-primary text-primary-foreground border-primary" : "bg-background"}`}
          >
            {o.label}
          </button>
        );
      })}
    </div>
  );
}

function ExcludeUnknownCheckbox({
  field, buf, hasValue, onToggle, label = "Exclude unknown",
}: {
  field: ExcludeUnknownField;
  buf: FilterState;
  hasValue: boolean;
  onToggle: (k: ExcludeUnknownField, checked: boolean) => void;
  label?: string;
}) {
  const checked = !!buf.filters.exclude_unknown?.includes(field);
  return (
    <div className="mt-2 flex items-center gap-2">
      <Checkbox
        id={`exclude-${field}`}
        checked={checked}
        disabled={hasValue}
        onCheckedChange={(v) => onToggle(field, !!v)}
      />
      <Label htmlFor={`exclude-${field}`} className={`text-xs ${hasValue ? "text-muted-foreground" : ""}`}>{label}</Label>
    </div>
  );
}

function TagInput({
  value, onChange, placeholder, tone,
}: {
  value: string[];
  onChange: (v: string[]) => void;
  placeholder?: string;
  tone?: "danger";
}) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const t = draft.trim().toLowerCase();
    if (!t) return;
    if (!value.includes(t)) onChange([...value, t]);
    setDraft("");
  };
  return (
    <div>
      <div className="flex flex-wrap gap-1.5 mb-2">
        {value.map((t) => (
          <Badge key={t} variant={tone === "danger" ? "destructive" : "secondary"}>
            {t}
            <button type="button" aria-label={`Remove ${t}`} className="ml-1" onClick={() => onChange(value.filter((x) => x !== t))}>
              <X className="h-3 w-3" />
            </button>
          </Badge>
        ))}
      </div>
      <Input
        value={draft}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }}
        onBlur={add}
        placeholder={placeholder}
        className={tone === "danger" ? "border-destructive/60" : undefined}
      />
    </div>
  );
}
```

- [ ] **Step 2: Type-check**

```bash
cd apps/web && npx tsc --noEmit
```

- [ ] **Step 3: Commit**

```bash
git add apps/web/src/features/jobs/components/advanced-filters-sheet.tsx
git commit -m "Web jobs: AdvancedFiltersSheet with buffered apply, exclude-unknown, skills_exclude

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 22: ClusterList client component

**Files:**
- Create: `apps/web/src/features/jobs/components/cluster-list.tsx`

- [ ] **Step 1: Implement**

```tsx
"use client";
import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";
import { Skeleton } from "@/components/ui/skeleton";
import { Button } from "@/components/ui/button";
import { Container } from "@/components/layout/container";
import { ClusterRow } from "./cluster-row";
import { PaginationBar } from "./pagination-bar";
import { PrimaryFilterBar } from "./primary-filter-bar";
import { AdvancedFiltersSheet } from "./advanced-filters-sheet";
import { searchClusters } from "../api";
import { parseSearchParams, toSearchParams, toApiRequest, type FilterState } from "../filter-schema";

const PAGE_SIZE = 20;

export function ClusterList() {
  const router = useRouter();
  const sp = useSearchParams();
  const state = useMemo(() => {
    try { return parseSearchParams(sp ? new URLSearchParams(sp.toString()) : new URLSearchParams()); }
    catch { return { filters: {}, sort: { field: "posted_at" as const, direction: "desc" as const }, page: 1 }; }
  }, [sp]);

  const [advancedOpen, setAdvancedOpen] = useState(false);

  const { data, isFetching, isError, refetch } = useQuery({
    queryKey: ["clusters", state],
    queryFn: () => searchClusters(toApiRequest(state, PAGE_SIZE)),
    placeholderData: keepPreviousData,
  });

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;
  const advancedCount = Object.keys(state.filters).filter((k) =>
    !["employment_type", "remote_policy", "country_iso2", "seniority"].includes(k),
  ).length;

  const navigate = (next: FilterState) => {
    const params = toSearchParams(next).toString();
    router.replace(params ? `/?${params}` : "/", { scroll: false });
  };

  return (
    <>
      <PrimaryFilterBar
        state={state}
        advancedCount={advancedCount}
        onChange={navigate}
        onOpenAdvanced={() => setAdvancedOpen(true)}
      />
      <AdvancedFiltersSheet
        open={advancedOpen}
        state={state}
        onOpenChange={setAdvancedOpen}
        onApply={(s) => { setAdvancedOpen(false); navigate(s); }}
      />
      <Container className="py-6">
        <p className="text-sm text-muted-foreground mb-4">
          {data ? `${data.total} job${data.total === 1 ? "" : "s"}` : "Loading…"}
        </p>
        {isError && (
          <div role="alert" className="rounded border border-destructive/60 bg-destructive/10 p-4">
            Couldn't load jobs. <Button variant="link" onClick={() => refetch()}>Retry</Button>
          </div>
        )}
        {isFetching && !data && (
          <div className="space-y-3">
            {Array.from({ length: 8 }).map((_, i) => <Skeleton key={i} className="h-24 rounded-lg" />)}
          </div>
        )}
        {data && data.items.length === 0 && (
          <div className="text-center py-16 text-muted-foreground">
            <p>No jobs match these filters.</p>
            <Button variant="link" onClick={() => navigate({ filters: {}, sort: state.sort, page: 1 })}>
              Clear all filters
            </Button>
          </div>
        )}
        {data && data.items.length > 0 && (
          <ul className="space-y-3 sm:space-y-4">
            {data.items.map((item) => (
              <li key={item.id}><ClusterRow data={item} /></li>
            ))}
          </ul>
        )}
        <PaginationBar
          current={state.page}
          total={totalPages}
          onChange={(p) => navigate({ ...state, page: p })}
          compact={typeof window !== "undefined" ? window.matchMedia("(max-width: 640px)").matches : false}
        />
      </Container>
    </>
  );
}
```

- [ ] **Step 2: Type-check**

```bash
cd apps/web && npx tsc --noEmit
```

- [ ] **Step 3: Commit**

```bash
git add apps/web/src/features/jobs/components/cluster-list.tsx
git commit -m "Web jobs: ClusterList client component wires filters, query, pagination

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 23: Home page (RSC shell with prefetch + hydration)

**Files:**
- Modify: `apps/web/src/app/page.tsx`

- [ ] **Step 1: Implement**

```tsx
import { Header } from "@/components/layout/header";
import { Footer } from "@/components/layout/footer";
import { Container } from "@/components/layout/container";
import { ClusterList } from "@/features/jobs/components/cluster-list";
import { HydrationBoundary, dehydrate } from "@tanstack/react-query";
import { makeQueryClient } from "@/lib/query-client";
import { searchClusters } from "@/features/jobs/api";
import { parseSearchParams, toApiRequest } from "@/features/jobs/filter-schema";

export const dynamic = "force-dynamic";

export default async function HomePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = await searchParams;
  const urlSp = new URLSearchParams();
  Object.entries(sp).forEach(([k, v]) => {
    if (typeof v === "string") urlSp.set(k, v);
    else if (Array.isArray(v)) urlSp.set(k, v.join(","));
  });

  let parsed;
  try { parsed = parseSearchParams(urlSp); }
  catch { parsed = { filters: {}, sort: { field: "posted_at" as const, direction: "desc" as const }, page: 1 }; }

  const queryClient = makeQueryClient();
  try {
    await queryClient.prefetchQuery({
      queryKey: ["clusters", parsed],
      queryFn: () => searchClusters(toApiRequest(parsed, 20)),
    });
  } catch {
    /* tolerate prefetch failure — client will refetch and surface the error */
  }

  return (
    <>
      <Header />
      <main className="flex-1">
        <Container className="pt-8 pb-2">
          <h1 className="text-2xl font-semibold">Latest jobs across portals</h1>
          <p className="text-sm text-muted-foreground mt-1">Aggregated, deduplicated, and ranked by posting date.</p>
        </Container>
        <HydrationBoundary state={dehydrate(queryClient)}>
          <ClusterList />
        </HydrationBoundary>
      </main>
      <Footer />
    </>
  );
}
```

This matches the spec's "RSC prefetches page 1 + dehydrates to the client" pattern. The query key in the RSC matches the one in `<ClusterList>`, so hydration is a cache hit on first paint.

- [ ] **Step 2: Manual smoke**

Start the backend (`make dev-up` or run uvicorn directly) and the web dev server (`npm run dev`). Visit `http://localhost:3000/`. Expect the list to render with real data, filter chips to work, and the URL to update on each change.

- [ ] **Step 3: Commit**

```bash
git add apps/web/src/app/page.tsx
git commit -m "Web: home page renders Header + Hero + ClusterList + Footer

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 24: PortalLink + ClusterDetail body (+ /jobs/[id] route)

**Files:**
- Create: `apps/web/src/features/jobs/components/portal-link.tsx`
- Create: `apps/web/src/features/jobs/components/cluster-detail.tsx`
- Create: `apps/web/src/app/jobs/[id]/page.tsx`
- Create: `apps/web/tests/unit/portal-link.test.tsx`

- [ ] **Step 1: portal-link test**

```tsx
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { PortalLink } from "@/features/jobs/components/portal-link";

describe("<PortalLink>", () => {
  it("opens in a new tab with safe rel attributes", () => {
    render(<PortalLink portalId="lever" portalName="Lever" filename="lever.svg" url="https://example.com/job/1" />);
    const link = screen.getByRole("link", { name: /apply on Lever/i });
    expect(link).toHaveAttribute("href", "https://example.com/job/1");
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", expect.stringContaining("noopener"));
    expect(link).toHaveAttribute("rel", expect.stringContaining("noreferrer"));
  });

  it("shows portal name and host", () => {
    render(<PortalLink portalId="x" portalName="X Co" filename={null} url="https://jobs.x.com/abc" />);
    expect(screen.getByText("X Co")).toBeInTheDocument();
    expect(screen.getByText(/jobs\.x\.com/)).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: portal-link.tsx**

```tsx
"use client";
import { PortalIcon } from "./portal-icon";
import { ExternalLink } from "lucide-react";

export function PortalLink({
  portalId, portalName, filename, url,
}: {
  portalId: string;
  portalName: string;
  filename: string | null;
  url: string;
}) {
  const host = (() => { try { return new URL(url).host; } catch { return url; } })();
  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer"
      aria-label={`Apply on ${portalName}`}
      className="flex items-center gap-3 p-3 rounded-lg border hover:border-primary/40 hover:bg-accent/40 transition"
    >
      <PortalIcon filename={filename} portalId={portalId} portalName={portalName} size={32} />
      <div className="flex-1 min-w-0">
        <p className="font-medium">{portalName}</p>
        <p className="text-xs text-muted-foreground truncate">{host}</p>
      </div>
      <span className="inline-flex items-center text-sm font-medium text-primary">
        Apply <ExternalLink className="ml-1 h-3.5 w-3.5" />
      </span>
    </a>
  );
}
```

- [ ] **Step 3: cluster-detail.tsx**

```tsx
"use client";
import { useQuery } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import rehypeSanitize, { defaultSchema } from "rehype-sanitize";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import Link from "next/link";
import { ChevronLeft } from "lucide-react";
import { getCluster } from "../api";
import { PortalLink } from "./portal-link";
import { formatSalary, relativeTime } from "@/lib/format";
import { countryByCode } from "@/lib/countries";

const sanitizeSchema = {
  ...defaultSchema,
  tagNames: ["h1","h2","h3","h4","h5","h6","p","ul","ol","li","strong","em","code","pre","a","blockquote","hr","br"],
  attributes: { ...defaultSchema.attributes, a: ["href","title"] },
};

export function ClusterDetail({ id, withBack = false }: { id: string; withBack?: boolean }) {
  const { data, isLoading, isError } = useQuery({ queryKey: ["cluster", id], queryFn: () => getCluster(id) });

  if (isLoading) return <SkeletonView />;
  if (isError || !data) return (
    <div className="p-8 text-center">
      <p className="text-muted-foreground">We couldn't find this job.</p>
      <Link href="/" className="text-primary underline">Go back to results</Link>
    </div>
  );

  const salary = formatSalary(data.salary_min, data.salary_max, data.salary_currency, data.salary_period);
  const primaryLoc = data.locations.find((l) => l.is_primary) ?? data.locations[0];
  const country = primaryLoc ? countryByCode(primaryLoc.country_iso2 ?? undefined) : undefined;

  return (
    <article className="mx-auto max-w-3xl px-4 sm:px-6 py-8 space-y-6">
      {withBack && (
        <Link href="/" className="inline-flex items-center text-sm text-muted-foreground hover:text-foreground">
          <ChevronLeft className="h-4 w-4 mr-1" /> Back to results
        </Link>
      )}
      <header>
        <h1 className="text-2xl font-semibold">{data.title}</h1>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {data.employment_type && <Badge variant="secondary">{data.employment_type.replace("_","-")}</Badge>}
          {data.remote_policy && <Badge variant="secondary">{data.remote_policy}</Badge>}
          {data.seniority && <Badge variant="secondary">{data.seniority}</Badge>}
          {data.education_min && <Badge variant="secondary">{data.education_min}+</Badge>}
        </div>
        <p className="mt-2 text-sm text-muted-foreground">
          {[salary, primaryLoc?.city, country?.name].filter(Boolean).join(" · ")}
        </p>
        <p className="mt-1 text-xs text-muted-foreground">
          {data.member_count} source{data.member_count === 1 ? "" : "s"}
          {data.posted_at ? ` · Posted ${relativeTime(data.posted_at)}` : ""}
        </p>
      </header>

      <section>
        <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">Sources</h2>
        <div className="space-y-2">
          {data.members.map((m) => (
            <PortalLink key={m.job_id} portalId={m.portal_id} portalName={m.portal_name}
              filename={m.portal_icon_filename} url={m.canonical_url} />
          ))}
        </div>
      </section>

      {data.description_markdown && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">About this role</h2>
          <div className="prose prose-sm max-w-none">
            <ReactMarkdown
              remarkPlugins={[remarkGfm]}
              rehypePlugins={[[rehypeSanitize, sanitizeSchema]]}
              components={{ a: (p) => <a {...p} target="_blank" rel="noopener nofollow" /> }}
            >
              {data.description_markdown}
            </ReactMarkdown>
          </div>
        </section>
      )}

      {(salary || data.salary_equity != null || data.salary_commission != null) && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">Compensation</h2>
          <ul className="text-sm space-y-1">
            {salary && <li>{salary}</li>}
            {data.salary_equity != null && <li>Equity: {data.salary_equity ? "yes" : "no"}</li>}
            {data.salary_commission != null && <li>Commission: {data.salary_commission ? "yes" : "no"}</li>}
          </ul>
        </section>
      )}

      {data.locations.length > 0 && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">Location</h2>
          <ul className="text-sm space-y-1">
            {data.locations.map((l, i) => {
              const c = countryByCode(l.country_iso2 ?? undefined);
              const parts = [l.city, l.region, c?.name].filter(Boolean).join(", ");
              return <li key={i}>{l.is_primary ? <strong>Primary: </strong> : null}{parts || l.raw_text}</li>;
            })}
            {data.relocation_offered != null && <li>Relocation: {data.relocation_offered ? "offered" : "not offered"}</li>}
            {data.visa_sponsorship && <li>Visa sponsorship: {data.visa_sponsorship.replace("_", " ")}</li>}
          </ul>
        </section>
      )}

      {(data.experience_min_years || data.experience_max_years || data.education_min) && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">Requirements</h2>
          <ul className="text-sm space-y-1">
            {(data.experience_min_years || data.experience_max_years) && (
              <li>
                Experience:{" "}
                {data.experience_min_years ?? "?"}
                {data.experience_max_years ? `–${data.experience_max_years}` : "+"} years
              </li>
            )}
            {data.education_min && <li>Education minimum: {data.education_min}</li>}
          </ul>
        </section>
      )}

      {data.skills && data.skills.length > 0 && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">Skills</h2>
          <div className="flex flex-wrap gap-1.5">
            {data.skills.map((s) => <Badge key={s} variant="outline">{s}</Badge>)}
          </div>
        </section>
      )}

      {data.languages.length > 0 && (
        <section>
          <h2 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground mb-2">Languages</h2>
          <ul className="text-sm space-y-1">
            {data.languages.map((l, i) => (
              <li key={i}>{l.language_iso639_1.toUpperCase()} — {l.requirement}{l.level ? ` (${l.level})` : ""}</li>
            ))}
          </ul>
        </section>
      )}
    </article>
  );
}

function SkeletonView() {
  return (
    <div className="mx-auto max-w-3xl px-4 sm:px-6 py-8 space-y-4">
      <Skeleton className="h-8 w-2/3" />
      <Skeleton className="h-5 w-1/3" />
      <Skeleton className="h-24 w-full" />
      <Skeleton className="h-32 w-full" />
    </div>
  );
}
```

- [ ] **Step 4: app/jobs/[id]/page.tsx**

```tsx
import { Header } from "@/components/layout/header";
import { Footer } from "@/components/layout/footer";
import { ClusterDetail } from "@/features/jobs/components/cluster-detail";

export default async function ClusterDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <>
      <Header />
      <main className="flex-1">
        <ClusterDetail id={id} withBack />
      </main>
      <Footer />
    </>
  );
}
```

- [ ] **Step 5: Run unit tests**

```bash
cd apps/web && npm test -- portal-link
```

Expected: 2 tests pass.

- [ ] **Step 6: Commit**

```bash
git add apps/web/src/features/jobs/components/portal-link.tsx \
        apps/web/src/features/jobs/components/cluster-detail.tsx \
        apps/web/src/app/jobs/[id]/page.tsx \
        apps/web/tests/unit/portal-link.test.tsx
git commit -m "Web jobs: PortalLink + ClusterDetail + /jobs/[id] standalone page

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 25: Intercepted modal route

**Files:**
- Create: `apps/web/src/app/@modal/default.tsx`
- Create: `apps/web/src/app/@modal/(.)jobs/[id]/page.tsx`
- Create: `apps/web/src/features/jobs/components/cluster-detail-overlay.tsx`

- [ ] **Step 1: default.tsx**

```tsx
export default function DefaultModal() { return null; }
```

- [ ] **Step 2: cluster-detail-overlay.tsx**

```tsx
"use client";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { useRouter } from "next/navigation";
import { ClusterDetail } from "./cluster-detail";
import { Button } from "@/components/ui/button";
import { ChevronLeft, X } from "lucide-react";

export function ClusterDetailOverlay({ id }: { id: string }) {
  const router = useRouter();
  const close = () => router.back();
  return (
    <Dialog open onOpenChange={(v) => !v && close()}>
      <DialogContent className="w-screen h-[100dvh] max-w-none rounded-none p-0 sm:rounded-lg sm:w-[min(880px,90vw)] sm:h-[min(900px,90vh)]">
        <div className="flex h-full flex-col">
          <div className="flex items-center justify-between border-b px-4 sm:px-6 h-12">
            <Button variant="ghost" size="sm" onClick={close} aria-label="Back to results">
              <ChevronLeft className="h-4 w-4 mr-1" /> Back to results
            </Button>
            <Button variant="ghost" size="icon" onClick={close} aria-label="Close">
              <X className="h-5 w-5" />
            </Button>
          </div>
          <div className="overflow-auto flex-1">
            <ClusterDetail id={id} />
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
```

- [ ] **Step 3: @modal/(.)jobs/[id]/page.tsx**

```tsx
import { ClusterDetailOverlay } from "@/features/jobs/components/cluster-detail-overlay";

export default async function InterceptedClusterDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ClusterDetailOverlay id={id} />;
}
```

- [ ] **Step 4: Manual smoke**

In `npm run dev`:

1. From `/`, click a cluster row → URL becomes `/jobs/<id>`, overlay opens. Press Esc → returns to `/`.
2. Open `/jobs/<id>` in a fresh tab → standalone page renders.
3. Cmd-click / right-click → opens in new tab as standalone.

- [ ] **Step 5: Commit**

```bash
git add apps/web/src/app/@modal/ apps/web/src/features/jobs/components/cluster-detail-overlay.tsx
git commit -m "Web: intercepted modal route renders cluster detail as fullscreen overlay

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 26: Stub pages (10 in total)

**Files:**
- Create: `apps/web/src/app/about/page.tsx`
- Create: `apps/web/src/app/how-it-works/page.tsx`
- Create: `apps/web/src/app/faq/page.tsx`
- Create: `apps/web/src/app/contact/page.tsx`
- Create: `apps/web/src/app/privacy/page.tsx`
- Create: `apps/web/src/app/terms/page.tsx`
- Create: `apps/web/src/app/cookies/page.tsx`
- Create: `apps/web/src/app/for-employers/page.tsx`
- Create: `apps/web/src/app/auth/sign-in/page.tsx`
- Create: `apps/web/src/app/auth/sign-up/page.tsx`
- Create: `apps/web/src/app/auth/reset-password/page.tsx`

- [ ] **Step 1: Create each as a one-liner**

Each page is identical in shape:

```tsx
import { StubContent } from "@/components/stub-content";
export default function Page() {
  return <StubContent title="About" body="Coming soon. This page will describe jobfitengine, our mission, and how we curate listings." />;
}
```

Use these titles and bodies (one sentence each, fit the page):

| File | Title | Body |
|---|---|---|
| `about/page.tsx` | "About" | "Coming soon. This page will describe jobfitengine, our mission, and how we aggregate listings across portals." |
| `how-it-works/page.tsx` | "How it works" | "Coming soon. We ingest job postings from many sources, normalize them into a shared schema, and deduplicate identical roles." |
| `faq/page.tsx` | "FAQ" | "Coming soon. Common questions about jobfitengine, our data sources, and our matching approach." |
| `contact/page.tsx` | "Contact" | "Coming soon. A contact form for general inquiries." |
| `privacy/page.tsx` | "Privacy policy" | "Coming soon. We treat resume and account data as sensitive and apply data-minimization principles." |
| `terms/page.tsx` | "Terms of service" | "Coming soon. Terms of use for visitors and registered users of jobfitengine." |
| `cookies/page.tsx` | "Cookie policy" | "Coming soon. How we use cookies and analytics, with opt-out controls." |
| `for-employers/page.tsx` | "For employers" | "Coming soon. A guided experience for employers to surface roles to the right candidates." |
| `auth/sign-in/page.tsx` | "Sign in" | "Coming soon. Authentication is not yet enabled." |
| `auth/sign-up/page.tsx` | "Sign up" | "Coming soon. Account creation will be available once authentication is wired in." |
| `auth/reset-password/page.tsx` | "Reset password" | "Coming soon. Password reset flow." |

- [ ] **Step 2: Smoke-test**

```bash
cd apps/web && npx tsc --noEmit
```

Visit each stub route in the browser — header and footer render, body shows.

- [ ] **Step 3: Commit**

```bash
git add apps/web/src/app/about apps/web/src/app/how-it-works apps/web/src/app/faq \
        apps/web/src/app/contact apps/web/src/app/privacy apps/web/src/app/terms \
        apps/web/src/app/cookies apps/web/src/app/for-employers apps/web/src/app/auth
git commit -m "Web: stub pages for About, FAQ, legal, employers, auth flows

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 27: Portal icon SVG assets

**Files:**
- Create: `apps/web/public/portal-icons/lever.svg`
- Create: `apps/web/public/portal-icons/ashby.svg`
- Create: `apps/web/public/portal-icons/realworkfromanywhere.svg`
- Create: `apps/web/public/portal-icons/workew.svg`
- Create: `apps/web/public/portal-icons/actiris-brussels.svg`
- Create: `apps/web/public/portal-icons/weworkremotely.svg`
- Create: `apps/web/public/portal-icons/remotive.svg`

- [ ] **Step 1: Provide neutral monogram SVGs**

For each portal, ship a 32×32 monochrome SVG that shows a 2-letter mark on a circular background. Use this template (substitute `LE` / `AS` / etc. and pick a complementary background color per portal):

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32" width="32" height="32">
  <circle cx="16" cy="16" r="16" fill="#1e293b"/>
  <text x="16" y="20" text-anchor="middle" font-family="-apple-system,Inter,sans-serif" font-size="11" font-weight="700" fill="#fff">LE</text>
</svg>
```

Suggested fills (pick any, just be consistent):

| Portal | Initials | Fill |
|---|---|---|
| lever | LE | `#1e293b` |
| ashby | AS | `#7c3aed` |
| realworkfromanywhere | RW | `#059669` |
| workew | WO | `#ea580c` |
| actiris-brussels | AB | `#0284c7` |
| weworkremotely | WW | `#dc2626` |
| remotive | RM | `#0d9488` |

These are placeholder marks. Replace with official assets (fair use) later.

- [ ] **Step 2: Update `config/portals.example.yml`**

For each portal entry, add a corresponding `icon:` line referencing the matching SVG filename:

```yaml
- id: lever-palantir
  name: Lever board (Palantir)
  icon: lever.svg
  enabled: true
  ...
```

Apply the same edit to all seven demo portals.

- [ ] **Step 3: Commit**

```bash
git add apps/web/public/portal-icons/ config/portals.example.yml
git commit -m "Web: ship monogram portal icons + reference them in portals.example.yml

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 28: README + .env-example updates

**Files:**
- Modify: `apps/web/README.md`
- Modify: `.env-example` (root)

- [ ] **Step 1: Web README**

Rewrite `apps/web/README.md` to reflect the new state:

```markdown
# Web application

The MVP search frontend for jobfitengine.

## Stack

- Next.js (App Router) — RSC + intercepting routes
- React 19 · TypeScript strict
- Tailwind CSS · shadcn/ui (Radix primitives)
- TanStack Query · zod
- react-markdown + rehype-sanitize
- next-themes (dark-mode plumbing, toggle off in MVP)
- Vitest + React Testing Library (unit)
- Playwright (e2e)

## Running

Backend must be reachable at `NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000`).

```bash
cp .env-example .env.local
npm install
npm run dev
```

## Testing

```bash
npm test          # vitest unit
npm run test:e2e  # playwright (needs API + web running)
```

## Structure

```
src/
  app/             # routes (App Router) — @modal for intercepted overlays
  features/jobs/   # cluster search feature (api, schema, components)
  components/      # ui primitives (shadcn), layout, theme
  lib/             # api client, query client, formatting, utilities
public/portal-icons/  # SVG marks referenced by portals.yml
tests/             # unit + e2e
```

## Configuration

| Env | Default | Notes |
|---|---|---|
| `NEXT_PUBLIC_API_BASE_URL` | `http://localhost:8000` | FastAPI base URL |
```

- [ ] **Step 2: Commit**

```bash
git add apps/web/README.md .env-example
git commit -m "Docs: update web README and env-example for MVP frontend

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 29: Playwright E2E — home + filters

**Files:**
- Create: `apps/web/tests/e2e/home.spec.ts`
- Create: `apps/web/tests/e2e/filters.spec.ts`

- [ ] **Step 1: home.spec.ts**

```ts
import { test, expect } from "@playwright/test";

test("home renders header, hero, list", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /Latest jobs across portals/i })).toBeVisible();
  await expect(page.getByText(/job(s)?/i).first()).toBeVisible();
});

test("mobile: hamburger opens the nav sheet", async ({ page, viewport }) => {
  test.skip(!viewport || viewport.width > 640, "mobile-only");
  await page.goto("/");
  await page.getByRole("button", { name: /open menu/i }).click();
  await expect(page.getByText("About")).toBeVisible();
});
```

- [ ] **Step 2: filters.spec.ts**

```ts
import { test, expect } from "@playwright/test";

test("applying employment_type updates URL and refetches", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /Employment/ }).click();
  await page.getByRole("checkbox", { name: "Full-time" }).click();
  await expect(page).toHaveURL(/employment_type=full_time/);
});

test("advanced sheet exclude_unknown writes to URL on Apply", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /More filters/ }).click();
  // Find any 'Exclude unknown' checkbox (first one):
  await page.getByLabel("Exclude unknown").first().check();
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page).toHaveURL(/exclude_unknown=/);
});
```

- [ ] **Step 3: Bring up the dev stack and run**

```bash
make dev-up
cd apps/web && npx playwright install --with-deps chromium
npx playwright test
```

Expected: tests pass. If they fail because the database is empty, seed it first (`make seed` if available; otherwise leave the tests as smoke and tighten once seed data exists).

- [ ] **Step 4: Commit**

```bash
git add apps/web/tests/e2e/home.spec.ts apps/web/tests/e2e/filters.spec.ts
git commit -m "Web e2e: home renders, filters update URL, advanced sheet applies

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 30: Playwright E2E — cluster detail (overlay + direct)

**Files:**
- Create: `apps/web/tests/e2e/cluster-detail.spec.ts`

- [ ] **Step 1: Write**

```ts
import { test, expect } from "@playwright/test";

test("clicking a cluster opens overlay; Esc closes", async ({ page }) => {
  await page.goto("/");
  const firstRow = page.locator("a[href^='/jobs/']").first();
  await firstRow.click();
  await expect(page).toHaveURL(/\/jobs\//);
  await expect(page.getByRole("button", { name: /Close/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/^\/(\?.*)?$/);
});

test("direct /jobs/[id] renders without overlay chrome", async ({ page, request }) => {
  // Discover an id by hitting the API:
  const res = await request.post(`${process.env.E2E_API_BASE_URL ?? "http://localhost:8000"}/api/v1/clusters/search`, {
    data: { page: { limit: 1, offset: 0 } },
  });
  const body = await res.json();
  const id = body.items?.[0]?.id;
  test.skip(!id, "no clusters in DB");

  await page.goto(`/jobs/${id}`);
  await expect(page.getByRole("link", { name: /Back to results/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Close/ })).toHaveCount(0);
});
```

- [ ] **Step 2: Run**

```bash
cd apps/web && npx playwright test cluster-detail
```

- [ ] **Step 3: Commit**

```bash
git add apps/web/tests/e2e/cluster-detail.spec.ts
git commit -m "Web e2e: cluster detail overlay open/close + direct route

Co-Authored-By: Claude Sonnet 4.6 <noreply@anthropic.com>"
```

---

## Task 31: Final verification

- [ ] **Step 1: Run the full test suite**

```bash
make test-api
cd packages/ingestion && python -m pytest
cd apps/web && npm test
cd apps/web && npx playwright test
```

Expected: all green.

- [ ] **Step 2: Manual UX checks**

1. Home loads, four primary filter dropdowns work.
2. Apply Employment + Country → URL reflects both, list refetches.
3. Open "More filters" → toggle Contract term, set Currency=EUR and Period=yearly, set Min=50000, check `Exclude unknown` on Seniority, Apply → URL contains all values; list refetches.
4. Type a skill into "must have", then the same skill (different case) into "must not have" — UI displays an error or the request is rejected on the server with a clear 422 (whichever you wired).
5. Click a row → fullscreen overlay opens, Esc closes, back-button works.
6. Open `/jobs/<id>` in a new tab → no overlay chrome.
7. Throttle to mobile viewport in DevTools → header collapses, filter bar collapses, pagination compact, detail full-bleed.
8. Inspect a row with a portal that has no icon — monogram renders. Replace a portal's `icon:` with a missing filename → monogram falls back.

- [ ] **Step 3: Commit any incidental fixes from manual testing as small follow-up commits.**

- [ ] **Step 4: Open a PR**

```bash
gh pr create --title "Frontend MVP (M6): search UI + backend extensions" --body "..."
```

PR body should reference the spec at `docs/superpowers/specs/2026-05-28-search-frontend-mvp-design.md` and link the plan.

---

## Done definition

- [ ] All 32 tasks complete (1, 2, 3, 4, 4b, 5–31)
- [ ] `make test-api` passes
- [ ] `cd packages/ingestion && python -m pytest` passes
- [ ] `cd apps/web && npm test` passes
- [ ] Playwright e2e passes against a live dev stack
- [ ] Manual UX checklist (Task 31 step 2) passes on desktop + mobile viewports
- [ ] Spec items in `Deferred / out of scope` remain unshipped — verify they were not implemented opportunistically
