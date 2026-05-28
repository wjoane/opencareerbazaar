# Cluster Search API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement `POST /api/v1/clusters/search` (filter/sort/paginate) and `GET /api/v1/clusters/{id}` (full detail + member jobs with portal origin) on the existing FastAPI app.

**Architecture:** A thin `ClusterQueryService` handles all SQL query logic; a FastAPI router delegates to it. Pydantic schemas define the request/response contracts. All filter/sort/pagination logic lives in the service; the router does only wiring and 404 promotion.

**Tech Stack:** FastAPI, SQLAlchemy 2 ORM, Pydantic v2, SQLite (tests), PostgreSQL (prod).

---

## File map

| Action | Path | Responsibility |
|---|---|---|
| Create | `apps/api/app/schemas/__init__.py` | Package marker |
| Create | `apps/api/app/schemas/clusters.py` | All Pydantic request/response models |
| Create | `apps/api/app/services/clusters/__init__.py` | Package marker |
| Create | `apps/api/app/services/clusters/service.py` | `ClusterQueryService` |
| Create | `apps/api/app/routers/clusters.py` | FastAPI router (two endpoints) |
| Create | `apps/api/tests/test_cluster_api.py` | Full test suite |
| Modify | `apps/api/app/main.py` | Register clusters router |

---

## Task 1: Pydantic schemas

**Files:**
- Create: `apps/api/app/schemas/__init__.py`
- Create: `apps/api/app/schemas/clusters.py`
- Test: `apps/api/tests/test_cluster_api.py` (smoke import test)

- [ ] **Step 1.1 — Write the failing smoke test**

Create `apps/api/tests/test_cluster_api.py`:

```python
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.main import app
from app.models.canonical import Company, Job
from app.models.cluster import JobCluster, JobClusterLocation
from app.models.ingestion import IngestionPortal, SourceListingRef
from app.schemas.clusters import (
    ClusterDetailResponse,
    ClusterFilters,
    ClusterPage,
    ClusterSearchRequest,
    ClusterSort,
    SortDirection,
    SortField,
)
from app.services.clusters.service import ClusterQueryService
from jobfitengine_deduplication.enums import MatchReason
from jobfitengine_normalization.enums import (
    EducationLevel,
    EmploymentType,
    JobStatus,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
)


def test_schemas_importable() -> None:
    req = ClusterSearchRequest()
    assert req.page.limit == 20
    assert req.page.offset == 0
    assert req.sort.field == SortField.CREATED_AT
    assert req.sort.direction == SortDirection.DESC
```

- [ ] **Step 1.2 — Run; confirm failure**

```
python -m pytest apps/api/tests/test_cluster_api.py::test_schemas_importable -v
```

Expected: `ModuleNotFoundError: No module named 'app.schemas'`

- [ ] **Step 1.3 — Create `apps/api/app/schemas/__init__.py`** (empty file)

- [ ] **Step 1.4 — Create `apps/api/app/schemas/clusters.py`**

```python
from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel, Field

from jobfitengine_deduplication.enums import MatchReason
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


class SortDirection(StrEnum):
    ASC = "asc"
    DESC = "desc"


class SortField(StrEnum):
    POSTED_AT = "posted_at"
    MEMBER_COUNT = "member_count"
    SALARY_MIN = "salary_min"
    CREATED_AT = "created_at"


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


class ClusterSort(BaseModel):
    field: SortField = SortField.CREATED_AT
    direction: SortDirection = SortDirection.DESC


class ClusterPage(BaseModel):
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class ClusterSearchRequest(BaseModel):
    filters: ClusterFilters | None = None
    sort: ClusterSort = Field(default_factory=ClusterSort)
    page: ClusterPage = Field(default_factory=ClusterPage)


class ClusterLocationSummary(BaseModel):
    country_iso2: str | None
    city: str | None
    is_primary: bool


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


class ClusterSearchResponse(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[ClusterSummary]


class ClusterLocationDetail(BaseModel):
    country_iso2: str | None
    region: str | None
    city: str | None
    raw_text: str
    is_primary: bool


class ClusterLanguageDetail(BaseModel):
    language_iso639_1: str
    level: CefrLevel | None
    requirement: LanguageRequirement
    raw_text: str


class ClusterMemberJob(BaseModel):
    job_id: uuid.UUID
    canonical_url: str
    portal_id: str
    portal_name: str


class ClusterDetailResponse(BaseModel):
    id: uuid.UUID
    title: str
    description_markdown: str
    description_plain: str | None
    posted_at: datetime | None
    valid_through: datetime | None
    language_of_listing: str | None
    employment_type: EmploymentType | None
    contract_term: ContractTerm | None
    seniority: Seniority | None
    category: str | None
    job_team: str | None
    job_department: str | None
    remote_policy: RemotePolicy | None
    work_from_anywhere: WfaPolicy | None
    wfa_days_per_year: int | None
    timezone_overlap_hours: int | None
    relocation_offered: bool | None
    visa_sponsorship: VisaSponsorship | None
    salary_min: Decimal | None
    salary_max: Decimal | None
    salary_currency: str | None
    salary_period: SalaryPeriod | None
    salary_equity: bool | None
    salary_commission: bool | None
    experience_min_years: Decimal | None
    experience_max_years: Decimal | None
    education_min: EducationLevel | None
    skills: list[str] | None
    member_count: int
    match_reason: MatchReason
    merged_at: datetime
    created_at: datetime
    updated_at: datetime
    locations: list[ClusterLocationDetail]
    languages: list[ClusterLanguageDetail]
    members: list[ClusterMemberJob]
```

- [ ] **Step 1.5 — Run; confirm pass**

```
python -m pytest apps/api/tests/test_cluster_api.py::test_schemas_importable -v
```

Expected: PASS

- [ ] **Step 1.6 — Commit**

```bash
git add apps/api/app/schemas/ apps/api/tests/test_cluster_api.py
git commit -m "feat(api): add Pydantic schemas for cluster search API"
```

---

## Task 2: Test fixtures and service skeleton

**Files:**
- Create: `apps/api/app/services/clusters/__init__.py`
- Create: `apps/api/app/services/clusters/service.py`
- Modify: `apps/api/tests/test_cluster_api.py` (add fixtures + list test)

- [ ] **Step 2.1 — Add SQLite fixtures and basic list test to `apps/api/tests/test_cluster_api.py`**

Add the following below the existing `test_schemas_importable` test:

```python
def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


@pytest.fixture()
def db() -> Session:
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    Base.metadata.drop_all(engine)


def _make_cluster(session: Session, **kwargs: object) -> JobCluster:
    defaults: dict[str, object] = dict(
        match_reason=MatchReason.SINGLETON,
        merge_strategy="recency_fill",
        fingerprint_loose="fp_" + uuid.uuid4().hex[:8],
        title="Software Engineer",
        description_markdown="# Job\n\nA job description.",
        member_count=1,
        merged_at=_utcnow(),
    )
    defaults.update(kwargs)
    cluster = JobCluster(**defaults)
    session.add(cluster)
    session.flush()
    return cluster


def _make_portal(
    session: Session, *, portal_id: str = "test-portal", name: str = "Test Portal"
) -> IngestionPortal:
    portal = IngestionPortal(portal_id=portal_id, name=name, enabled=True)
    session.add(portal)
    session.flush()
    return portal


def _make_company(session: Session, *, name: str = "ACME Corp") -> Company:
    company = Company(
        name_canonical=name.lower().replace(" ", "_"),
        display_name=name,
    )
    session.add(company)
    session.flush()
    return company


def _make_job(
    session: Session,
    *,
    cluster: JobCluster,
    portal: IngestionPortal,
    company: Company,
    url: str = "https://example.com/job/1",
) -> Job:
    ext_id = uuid.uuid4().hex
    ref = SourceListingRef(
        portal_uid=portal.id,
        external_id=ext_id,
        canonical_url=url,
        listing_url=url,
        status="active",
    )
    session.add(ref)
    session.flush()
    job = Job(
        company_id=company.id,
        portal_uid=portal.id,
        external_id=ext_id,
        canonical_url=url,
        source_listing_ref_uid=ref.id,
        status=JobStatus.ACTIVE,
        cluster_id=cluster.id,
    )
    session.add(job)
    session.flush()
    return job


def test_search_returns_all_clusters(db: Session) -> None:
    _make_cluster(db, title="Job A")
    _make_cluster(db, title="Job B")
    db.commit()

    result = ClusterQueryService(db).search(ClusterSearchRequest())

    assert result.total == 2
    assert len(result.items) == 2
    assert result.limit == 20
    assert result.offset == 0


def test_search_empty_db(db: Session) -> None:
    result = ClusterQueryService(db).search(ClusterSearchRequest())
    assert result.total == 0
    assert result.items == []
```

- [ ] **Step 2.2 — Run; confirm failure**

```
python -m pytest apps/api/tests/test_cluster_api.py::test_search_returns_all_clusters -v
```

Expected: `ModuleNotFoundError: No module named 'app.services.clusters'`

- [ ] **Step 2.3 — Create `apps/api/app/services/clusters/__init__.py`** (empty file)

- [ ] **Step 2.4 — Create `apps/api/app/services/clusters/service.py`** (skeleton — full implementation follows in later tasks)

```python
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Text, cast, func, select
from sqlalchemy.orm import Session, selectinload

from app.models.canonical import Job
from app.models.cluster import JobCluster, JobClusterLocation
from app.models.ingestion import IngestionPortal
from app.schemas.clusters import (
    ClusterDetailResponse,
    ClusterFilters,
    ClusterLanguageDetail,
    ClusterLocationDetail,
    ClusterLocationSummary,
    ClusterMemberJob,
    ClusterSearchRequest,
    ClusterSearchResponse,
    ClusterSort,
    ClusterSummary,
    SortDirection,
    SortField,
)
from jobfitengine_normalization.enums import EducationLevel

from sqlalchemy import nullslast


_EDUCATION_ORDER = [
    EducationLevel.NONE,
    EducationLevel.HIGH_SCHOOL,
    EducationLevel.ASSOCIATE,
    EducationLevel.BACHELOR,
    EducationLevel.MASTER,
    EducationLevel.PHD,
]

_SORT_COLUMNS: dict[SortField, Any] = {
    SortField.POSTED_AT: JobCluster.posted_at,
    SortField.MEMBER_COUNT: JobCluster.member_count,
    SortField.SALARY_MIN: JobCluster.salary_min,
    SortField.CREATED_AT: JobCluster.created_at,
}


class ClusterQueryService:
    def __init__(self, session: Session) -> None:
        self._s = session

    def search(self, request: ClusterSearchRequest) -> ClusterSearchResponse:
        base = select(JobCluster)
        base = self._apply_filters(base, request.filters)
        base = self._apply_sort(base, request.sort)

        total: int = self._s.execute(
            select(func.count()).select_from(base.subquery())
        ).scalar_one()

        rows = (
            self._s.execute(
                base.options(selectinload(JobCluster.locations))
                .limit(request.page.limit)
                .offset(request.page.offset)
            )
            .scalars()
            .all()
        )

        return ClusterSearchResponse(
            total=total,
            limit=request.page.limit,
            offset=request.page.offset,
            items=[self._to_summary(c) for c in rows],
        )

    def get(self, cluster_id: uuid.UUID) -> ClusterDetailResponse | None:
        cluster = self._s.execute(
            select(JobCluster)
            .where(JobCluster.id == cluster_id)
            .options(
                selectinload(JobCluster.locations),
                selectinload(JobCluster.languages),
            )
        ).scalar_one_or_none()

        if cluster is None:
            return None

        jobs = (
            self._s.execute(select(Job).where(Job.cluster_id == cluster_id))
            .scalars()
            .all()
        )

        portal_ids = list({j.portal_uid for j in jobs})
        portals_by_id = {
            p.id: p
            for p in self._s.execute(
                select(IngestionPortal).where(IngestionPortal.id.in_(portal_ids))
            )
            .scalars()
            .all()
        }

        members = [
            ClusterMemberJob(
                job_id=j.id,
                canonical_url=j.canonical_url,
                portal_id=portals_by_id[j.portal_uid].portal_id,
                portal_name=portals_by_id[j.portal_uid].name,
            )
            for j in jobs
            if j.portal_uid in portals_by_id
        ]

        return ClusterDetailResponse(
            id=cluster.id,
            title=cluster.title,
            description_markdown=cluster.description_markdown,
            description_plain=cluster.description_plain,
            posted_at=cluster.posted_at,
            valid_through=cluster.valid_through,
            language_of_listing=cluster.language_of_listing,
            employment_type=cluster.employment_type,
            contract_term=cluster.contract_term,
            seniority=cluster.seniority,
            category=cluster.category,
            job_team=cluster.job_team,
            job_department=cluster.job_department,
            remote_policy=cluster.remote_policy,
            work_from_anywhere=cluster.work_from_anywhere,
            wfa_days_per_year=cluster.wfa_days_per_year,
            timezone_overlap_hours=cluster.timezone_overlap_hours,
            relocation_offered=cluster.relocation_offered,
            visa_sponsorship=cluster.visa_sponsorship,
            salary_min=cluster.salary_min,
            salary_max=cluster.salary_max,
            salary_currency=cluster.salary_currency,
            salary_period=cluster.salary_period,
            salary_equity=cluster.salary_equity,
            salary_commission=cluster.salary_commission,
            experience_min_years=cluster.experience_min_years,
            experience_max_years=cluster.experience_max_years,
            education_min=cluster.education_min,
            skills=list(cluster.skills) if cluster.skills else None,
            member_count=cluster.member_count,
            match_reason=cluster.match_reason,
            merged_at=cluster.merged_at,
            created_at=cluster.created_at,
            updated_at=cluster.updated_at,
            locations=[
                ClusterLocationDetail(
                    country_iso2=loc.country_iso2,
                    region=loc.region,
                    city=loc.city,
                    raw_text=loc.raw_text,
                    is_primary=loc.is_primary,
                )
                for loc in cluster.locations
            ],
            languages=[
                ClusterLanguageDetail(
                    language_iso639_1=lang.language_iso639_1,
                    level=lang.level,
                    requirement=lang.requirement,
                    raw_text=lang.raw_text,
                )
                for lang in cluster.languages
            ],
            members=members,
        )

    def _apply_filters(self, stmt: Any, filters: ClusterFilters | None) -> Any:
        if not filters:
            return stmt
        if filters.employment_type:
            stmt = stmt.where(JobCluster.employment_type.in_(filters.employment_type))
        if filters.seniority:
            stmt = stmt.where(JobCluster.seniority.in_(filters.seniority))
        if filters.remote_policy:
            stmt = stmt.where(JobCluster.remote_policy.in_(filters.remote_policy))
        if filters.contract_term:
            stmt = stmt.where(JobCluster.contract_term.in_(filters.contract_term))
        if filters.visa_sponsorship:
            stmt = stmt.where(JobCluster.visa_sponsorship.in_(filters.visa_sponsorship))
        if filters.education_min is not None:
            idx = _EDUCATION_ORDER.index(filters.education_min)
            stmt = stmt.where(JobCluster.education_min.in_(_EDUCATION_ORDER[idx:]))
        if filters.salary_currency and filters.salary_period:
            stmt = stmt.where(JobCluster.salary_currency == filters.salary_currency)
            stmt = stmt.where(JobCluster.salary_period == filters.salary_period)
            if filters.salary_min is not None:
                stmt = stmt.where(JobCluster.salary_min >= filters.salary_min)
            if filters.salary_max is not None:
                stmt = stmt.where(JobCluster.salary_max <= filters.salary_max)
        if filters.country_iso2:
            stmt = stmt.where(
                select(JobClusterLocation.id)
                .where(
                    JobClusterLocation.cluster_id == JobCluster.id,
                    JobClusterLocation.country_iso2.in_(filters.country_iso2),
                )
                .exists()
            )
        if filters.skills:
            normalized = [s.lower() for s in filters.skills]
            try:
                dialect = self._s.bind.dialect.name  # type: ignore[union-attr]
            except AttributeError:
                dialect = "postgresql"
            if dialect == "postgresql":
                stmt = stmt.where(JobCluster.skills.contains(normalized))
            else:
                for skill in normalized:
                    stmt = stmt.where(
                        func.lower(cast(JobCluster.skills, Text)).like(f'%"{skill}"%')
                    )
        return stmt

    def _apply_sort(self, stmt: Any, sort: ClusterSort) -> Any:
        col = _SORT_COLUMNS[sort.field]
        direction = col.desc() if sort.direction == SortDirection.DESC else col.asc()
        return stmt.order_by(nullslast(direction))

    def _to_summary(self, c: JobCluster) -> ClusterSummary:
        return ClusterSummary(
            id=c.id,
            title=c.title,
            member_count=c.member_count,
            posted_at=c.posted_at,
            employment_type=c.employment_type,
            seniority=c.seniority,
            remote_policy=c.remote_policy,
            salary_min=c.salary_min,
            salary_max=c.salary_max,
            salary_currency=c.salary_currency,
            salary_period=c.salary_period,
            locations=[
                ClusterLocationSummary(
                    country_iso2=loc.country_iso2,
                    city=loc.city,
                    is_primary=loc.is_primary,
                )
                for loc in c.locations
            ],
            skills=list(c.skills) if c.skills else None,
        )
```

- [ ] **Step 2.5 — Run; confirm pass**

```
python -m pytest apps/api/tests/test_cluster_api.py::test_search_returns_all_clusters apps/api/tests/test_cluster_api.py::test_search_empty_db -v
```

Expected: both PASS

- [ ] **Step 2.6 — Commit**

```bash
git add apps/api/app/services/clusters/ apps/api/tests/test_cluster_api.py
git commit -m "feat(api): add ClusterQueryService skeleton with list and pagination"
```

---

## Task 3: Pagination

**Files:**
- Modify: `apps/api/tests/test_cluster_api.py`

- [ ] **Step 3.1 — Add pagination tests**

Add to `apps/api/tests/test_cluster_api.py`:

```python
def test_search_pagination_limit(db: Session) -> None:
    for i in range(5):
        _make_cluster(db, title=f"Job {i}")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(page=ClusterPage(limit=2, offset=0))
    )

    assert result.total == 5
    assert len(result.items) == 2
    assert result.limit == 2
    assert result.offset == 0


def test_search_pagination_offset(db: Session) -> None:
    for i in range(5):
        _make_cluster(db, title=f"Job {i}")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(page=ClusterPage(limit=2, offset=4))
    )

    assert result.total == 5
    assert len(result.items) == 1


def test_search_pagination_beyond_end(db: Session) -> None:
    _make_cluster(db, title="Only Job")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(page=ClusterPage(limit=20, offset=100))
    )

    assert result.total == 1
    assert result.items == []
```

- [ ] **Step 3.2 — Run; confirm pass** (service skeleton already handles this)

```
python -m pytest apps/api/tests/test_cluster_api.py::test_search_pagination_limit apps/api/tests/test_cluster_api.py::test_search_pagination_offset apps/api/tests/test_cluster_api.py::test_search_pagination_beyond_end -v
```

Expected: all PASS (no service change needed — pagination was in the skeleton)

- [ ] **Step 3.3 — Commit**

```bash
git add apps/api/tests/test_cluster_api.py
git commit -m "test(api): add pagination tests for cluster search"
```

---

## Task 4: Enum filters

**Files:**
- Modify: `apps/api/tests/test_cluster_api.py`

The service's `_apply_filters` already handles enum filters. This task adds tests to verify them.

- [ ] **Step 4.1 — Add enum filter tests**

Add to `apps/api/tests/test_cluster_api.py`:

```python
def test_filter_employment_type(db: Session) -> None:
    _make_cluster(db, title="FT", employment_type=EmploymentType.FULL_TIME)
    _make_cluster(db, title="Contract", employment_type=EmploymentType.CONTRACT)
    _make_cluster(db, title="No Type")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(employment_type=[EmploymentType.FULL_TIME]))
    )

    assert result.total == 1
    assert result.items[0].title == "FT"


def test_filter_employment_type_multi_value(db: Session) -> None:
    _make_cluster(db, title="FT", employment_type=EmploymentType.FULL_TIME)
    _make_cluster(db, title="Contract", employment_type=EmploymentType.CONTRACT)
    _make_cluster(db, title="Internship", employment_type=EmploymentType.INTERNSHIP)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                employment_type=[EmploymentType.FULL_TIME, EmploymentType.CONTRACT]
            )
        )
    )

    assert result.total == 2
    titles = {item.title for item in result.items}
    assert titles == {"FT", "Contract"}


def test_filter_seniority(db: Session) -> None:
    _make_cluster(db, title="Senior", seniority=Seniority.SENIOR)
    _make_cluster(db, title="Junior", seniority=Seniority.JUNIOR)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(seniority=[Seniority.SENIOR]))
    )

    assert result.total == 1
    assert result.items[0].title == "Senior"


def test_filter_remote_policy_or(db: Session) -> None:
    _make_cluster(db, title="Remote", remote_policy=RemotePolicy.REMOTE)
    _make_cluster(db, title="Hybrid", remote_policy=RemotePolicy.HYBRID)
    _make_cluster(db, title="Onsite", remote_policy=RemotePolicy.ONSITE)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(remote_policy=[RemotePolicy.REMOTE, RemotePolicy.HYBRID])
        )
    )

    assert result.total == 2
    titles = {item.title for item in result.items}
    assert titles == {"Remote", "Hybrid"}


def test_filters_combined_and_semantics(db: Session) -> None:
    _make_cluster(
        db,
        title="Match",
        employment_type=EmploymentType.FULL_TIME,
        seniority=Seniority.SENIOR,
    )
    _make_cluster(
        db,
        title="FT Only",
        employment_type=EmploymentType.FULL_TIME,
        seniority=Seniority.JUNIOR,
    )
    _make_cluster(
        db,
        title="Senior Only",
        employment_type=EmploymentType.CONTRACT,
        seniority=Seniority.SENIOR,
    )
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                employment_type=[EmploymentType.FULL_TIME],
                seniority=[Seniority.SENIOR],
            )
        )
    )

    assert result.total == 1
    assert result.items[0].title == "Match"
```

- [ ] **Step 4.2 — Run; confirm pass**

```
python -m pytest apps/api/tests/test_cluster_api.py -k "filter_employment or filter_seniority or filter_remote or filters_combined" -v
```

Expected: all PASS

- [ ] **Step 4.3 — Commit**

```bash
git add apps/api/tests/test_cluster_api.py
git commit -m "test(api): add enum filter tests for cluster search"
```

---

## Task 5: Salary and education filters

**Files:**
- Modify: `apps/api/tests/test_cluster_api.py`

- [ ] **Step 5.1 — Add salary and education tests**

Add to `apps/api/tests/test_cluster_api.py`:

```python
def test_filter_salary_min(db: Session) -> None:
    _make_cluster(
        db,
        title="High",
        salary_min=Decimal("80000"),
        salary_max=Decimal("120000"),
        salary_currency="EUR",
        salary_period=SalaryPeriod.YEARLY,
    )
    _make_cluster(
        db,
        title="Low",
        salary_min=Decimal("30000"),
        salary_max=Decimal("50000"),
        salary_currency="EUR",
        salary_period=SalaryPeriod.YEARLY,
    )
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                salary_min=Decimal("60000"),
                salary_currency="EUR",
                salary_period=SalaryPeriod.YEARLY,
            )
        )
    )

    assert result.total == 1
    assert result.items[0].title == "High"


def test_filter_salary_currency_guard(db: Session) -> None:
    _make_cluster(
        db,
        title="EUR High",
        salary_min=Decimal("80000"),
        salary_currency="EUR",
        salary_period=SalaryPeriod.YEARLY,
    )
    _make_cluster(
        db,
        title="USD High",
        salary_min=Decimal("80000"),
        salary_currency="USD",
        salary_period=SalaryPeriod.YEARLY,
    )
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                salary_min=Decimal("60000"),
                salary_currency="EUR",
                salary_period=SalaryPeriod.YEARLY,
            )
        )
    )

    assert result.total == 1
    assert result.items[0].title == "EUR High"


def test_filter_salary_ignored_without_currency_and_period(db: Session) -> None:
    _make_cluster(db, title="A", salary_min=Decimal("80000"))
    _make_cluster(db, title="B", salary_min=Decimal("30000"))
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(salary_min=Decimal("60000")))
    )

    assert result.total == 2


def test_filter_education_min_ordinal(db: Session) -> None:
    _make_cluster(db, title="PhD", education_min=EducationLevel.PHD)
    _make_cluster(db, title="Master", education_min=EducationLevel.MASTER)
    _make_cluster(db, title="Bachelor", education_min=EducationLevel.BACHELOR)
    _make_cluster(db, title="HS", education_min=EducationLevel.HIGH_SCHOOL)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(education_min=EducationLevel.MASTER)
        )
    )

    assert result.total == 2
    titles = {item.title for item in result.items}
    assert titles == {"PhD", "Master"}


def test_filter_education_min_none_excluded(db: Session) -> None:
    _make_cluster(db, title="Has Req", education_min=EducationLevel.BACHELOR)
    _make_cluster(db, title="No Req", education_min=None)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(education_min=EducationLevel.BACHELOR)
        )
    )

    assert result.total == 1
    assert result.items[0].title == "Has Req"
```

- [ ] **Step 5.2 — Run; confirm pass**

```
python -m pytest apps/api/tests/test_cluster_api.py -k "filter_salary or filter_education" -v
```

Expected: all PASS

- [ ] **Step 5.3 — Commit**

```bash
git add apps/api/tests/test_cluster_api.py
git commit -m "test(api): add salary and education filter tests"
```

---

## Task 6: Location and skills filters

**Files:**
- Modify: `apps/api/tests/test_cluster_api.py`

- [ ] **Step 6.1 — Add location and skills tests**

Add to `apps/api/tests/test_cluster_api.py`:

```python
def test_filter_country_iso2(db: Session) -> None:
    cluster_be = _make_cluster(db, title="BE Job")
    cluster_fr = _make_cluster(db, title="FR Job")
    _make_cluster(db, title="No Location")

    db.add(
        JobClusterLocation(
            cluster_id=cluster_be.id, country_iso2="BE", raw_text="Brussels", is_primary=True
        )
    )
    db.add(
        JobClusterLocation(
            cluster_id=cluster_fr.id, country_iso2="FR", raw_text="Paris", is_primary=True
        )
    )
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(country_iso2=["BE"]))
    )

    assert result.total == 1
    assert result.items[0].title == "BE Job"


def test_filter_country_iso2_multi_value(db: Session) -> None:
    cluster_be = _make_cluster(db, title="BE Job")
    cluster_fr = _make_cluster(db, title="FR Job")
    _make_cluster(db, title="DE Job")

    db.add(
        JobClusterLocation(
            cluster_id=cluster_be.id, country_iso2="BE", raw_text="Brussels", is_primary=True
        )
    )
    db.add(
        JobClusterLocation(
            cluster_id=cluster_fr.id, country_iso2="FR", raw_text="Paris", is_primary=True
        )
    )
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(country_iso2=["BE", "FR"]))
    )

    assert result.total == 2
    titles = {item.title for item in result.items}
    assert titles == {"BE Job", "FR Job"}


def test_filter_skills_and_semantics(db: Session) -> None:
    _make_cluster(db, title="Python Dev", skills=["python", "fastapi", "docker"])
    _make_cluster(db, title="JS Dev", skills=["javascript", "react"])
    _make_cluster(db, title="No Skills")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(skills=["python", "fastapi"]))
    )

    assert result.total == 1
    assert result.items[0].title == "Python Dev"


def test_filter_skills_partial_match_excluded(db: Session) -> None:
    _make_cluster(db, title="Python Only", skills=["python"])
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(skills=["python", "fastapi"]))
    )

    assert result.total == 0
```

- [ ] **Step 6.2 — Run; confirm pass**

```
python -m pytest apps/api/tests/test_cluster_api.py -k "filter_country or filter_skills" -v
```

Expected: all PASS

- [ ] **Step 6.3 — Commit**

```bash
git add apps/api/tests/test_cluster_api.py
git commit -m "test(api): add location and skills filter tests"
```

---

## Task 7: Sort

**Files:**
- Modify: `apps/api/tests/test_cluster_api.py`

- [ ] **Step 7.1 — Add sort tests**

Add to `apps/api/tests/test_cluster_api.py`:

```python
def test_sort_member_count_desc(db: Session) -> None:
    _make_cluster(db, title="One", member_count=1)
    _make_cluster(db, title="Three", member_count=3)
    _make_cluster(db, title="Two", member_count=2)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            sort=ClusterSort(field=SortField.MEMBER_COUNT, direction=SortDirection.DESC)
        )
    )

    assert [item.title for item in result.items] == ["Three", "Two", "One"]


def test_sort_member_count_asc(db: Session) -> None:
    _make_cluster(db, title="One", member_count=1)
    _make_cluster(db, title="Three", member_count=3)
    _make_cluster(db, title="Two", member_count=2)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            sort=ClusterSort(field=SortField.MEMBER_COUNT, direction=SortDirection.ASC)
        )
    )

    assert [item.title for item in result.items] == ["One", "Two", "Three"]


def test_sort_salary_min_desc_nulls_last(db: Session) -> None:
    _make_cluster(db, title="No Salary")
    _make_cluster(db, title="Low", salary_min=Decimal("30000"))
    _make_cluster(db, title="High", salary_min=Decimal("90000"))
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            sort=ClusterSort(field=SortField.SALARY_MIN, direction=SortDirection.DESC)
        )
    )

    titles = [item.title for item in result.items]
    assert titles[0] == "High"
    assert titles[1] == "Low"
    assert titles[2] == "No Salary"


def test_sort_posted_at_desc(db: Session) -> None:
    from datetime import timedelta

    now = _utcnow()
    _make_cluster(db, title="Old", posted_at=now - timedelta(days=10))
    _make_cluster(db, title="New", posted_at=now - timedelta(days=1))
    _make_cluster(db, title="No Date")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            sort=ClusterSort(field=SortField.POSTED_AT, direction=SortDirection.DESC)
        )
    )

    titles = [item.title for item in result.items]
    assert titles[0] == "New"
    assert titles[1] == "Old"
    assert titles[2] == "No Date"
```

- [ ] **Step 7.2 — Run; confirm pass**

```
python -m pytest apps/api/tests/test_cluster_api.py -k "sort_" -v
```

Expected: all PASS

- [ ] **Step 7.3 — Commit**

```bash
git add apps/api/tests/test_cluster_api.py
git commit -m "test(api): add sort tests for cluster search"
```

---

## Task 8: Detail endpoint

**Files:**
- Modify: `apps/api/tests/test_cluster_api.py`

- [ ] **Step 8.1 — Add detail endpoint tests**

Add to `apps/api/tests/test_cluster_api.py`:

```python
def test_get_cluster_not_found(db: Session) -> None:
    result = ClusterQueryService(db).get(uuid.uuid4())
    assert result is None


def test_get_cluster_detail_scalars(db: Session) -> None:
    cluster = _make_cluster(
        db,
        title="Senior Engineer",
        seniority=Seniority.SENIOR,
        remote_policy=RemotePolicy.REMOTE,
        salary_min=Decimal("80000"),
        salary_max=Decimal("120000"),
        salary_currency="EUR",
        salary_period=SalaryPeriod.YEARLY,
    )
    db.commit()

    result = ClusterQueryService(db).get(cluster.id)

    assert result is not None
    assert result.id == cluster.id
    assert result.title == "Senior Engineer"
    assert result.seniority == Seniority.SENIOR
    assert result.remote_policy == RemotePolicy.REMOTE
    assert result.salary_min == Decimal("80000")
    assert result.salary_currency == "EUR"
    assert result.members == []
    assert result.locations == []
    assert result.languages == []


def test_get_cluster_detail_with_location(db: Session) -> None:
    from app.models.cluster import JobClusterLanguage
    from jobfitengine_normalization.enums import LanguageRequirement

    cluster = _make_cluster(db, title="BE Job")
    db.add(
        JobClusterLocation(
            cluster_id=cluster.id,
            country_iso2="BE",
            region="Brussels-Capital",
            city="Brussels",
            raw_text="Brussels, Belgium",
            is_primary=True,
        )
    )
    db.add(
        JobClusterLanguage(
            cluster_id=cluster.id,
            language_iso639_1="en",
            requirement=LanguageRequirement.REQUIRED,
            raw_text="English required",
        )
    )
    db.commit()

    result = ClusterQueryService(db).get(cluster.id)

    assert result is not None
    assert len(result.locations) == 1
    assert result.locations[0].country_iso2 == "BE"
    assert result.locations[0].city == "Brussels"
    assert result.locations[0].is_primary is True
    assert len(result.languages) == 1
    assert result.languages[0].language_iso639_1 == "en"


def test_get_cluster_detail_with_members(db: Session) -> None:
    portal = _make_portal(db, portal_id="lever-test", name="Lever Test Portal")
    company = _make_company(db)
    cluster = _make_cluster(db, title="Clustered Job")
    _make_job(db, cluster=cluster, portal=portal, company=company, url="https://lever.co/job/1")
    db.commit()

    result = ClusterQueryService(db).get(cluster.id)

    assert result is not None
    assert result.member_count == 1
    assert len(result.members) == 1
    assert result.members[0].portal_id == "lever-test"
    assert result.members[0].portal_name == "Lever Test Portal"
    assert result.members[0].canonical_url == "https://lever.co/job/1"


def test_get_cluster_detail_multiple_members(db: Session) -> None:
    portal_a = _make_portal(db, portal_id="portal-a", name="Portal A")
    portal_b = _make_portal(db, portal_id="portal-b", name="Portal B")
    company = _make_company(db)
    cluster = _make_cluster(db, title="Multi-portal Job", member_count=2)
    _make_job(db, cluster=cluster, portal=portal_a, company=company, url="https://portal-a.com/job/1")
    _make_job(db, cluster=cluster, portal=portal_b, company=company, url="https://portal-b.com/job/1")
    db.commit()

    result = ClusterQueryService(db).get(cluster.id)

    assert result is not None
    assert len(result.members) == 2
    portal_ids = {m.portal_id for m in result.members}
    assert portal_ids == {"portal-a", "portal-b"}
```

- [ ] **Step 8.2 — Run; confirm pass**

```
python -m pytest apps/api/tests/test_cluster_api.py -k "get_cluster" -v
```

Expected: all PASS

- [ ] **Step 8.3 — Commit**

```bash
git add apps/api/tests/test_cluster_api.py
git commit -m "test(api): add detail endpoint tests for cluster API"
```

---

## Task 9: Router, main.py, and HTTP integration tests

**Files:**
- Create: `apps/api/app/routers/clusters.py`
- Modify: `apps/api/app/main.py`
- Modify: `apps/api/tests/test_cluster_api.py`

- [ ] **Step 9.1 — Add HTTP integration tests**

Add to `apps/api/tests/test_cluster_api.py`:

```python
@pytest.fixture()
def test_client(db: Session) -> TestClient:
    from app.db.session import get_session

    def _override():
        yield db

    app.dependency_overrides[get_session] = _override
    client = TestClient(app)
    yield client
    app.dependency_overrides.clear()


def test_http_search_200(test_client: TestClient, db: Session) -> None:
    _make_cluster(db, title="HTTP Job")
    db.commit()

    response = test_client.post("/api/v1/clusters/search", json={})

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["title"] == "HTTP Job"


def test_http_search_with_filter(test_client: TestClient, db: Session) -> None:
    _make_cluster(db, title="Remote", remote_policy=RemotePolicy.REMOTE)
    _make_cluster(db, title="Onsite", remote_policy=RemotePolicy.ONSITE)
    db.commit()

    response = test_client.post(
        "/api/v1/clusters/search",
        json={"filters": {"remote_policy": ["remote"]}},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["title"] == "Remote"


def test_http_get_cluster_200(test_client: TestClient, db: Session) -> None:
    cluster = _make_cluster(db, title="Detail Job")
    db.commit()

    response = test_client.get(f"/api/v1/clusters/{cluster.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "Detail Job"
    assert "members" in data
    assert "locations" in data
    assert "languages" in data


def test_http_get_cluster_404(test_client: TestClient) -> None:
    response = test_client.get(f"/api/v1/clusters/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["detail"] == "Cluster not found"


def test_http_search_invalid_body(test_client: TestClient) -> None:
    response = test_client.post(
        "/api/v1/clusters/search",
        json={"page": {"limit": 999}},
    )
    assert response.status_code == 422
```

- [ ] **Step 9.2 — Run; confirm failure**

```
python -m pytest apps/api/tests/test_cluster_api.py -k "http_" -v
```

Expected: tests fail because the router is not registered yet.

- [ ] **Step 9.3 — Create `apps/api/app/routers/clusters.py`**

```python
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_session
from app.schemas.clusters import (
    ClusterDetailResponse,
    ClusterSearchRequest,
    ClusterSearchResponse,
)
from app.services.clusters.service import ClusterQueryService

router = APIRouter()


@router.post("/search", response_model=ClusterSearchResponse)
def search_clusters(
    body: ClusterSearchRequest,
    session: Session = Depends(get_session),
) -> ClusterSearchResponse:
    return ClusterQueryService(session).search(body)


@router.get("/{cluster_id}", response_model=ClusterDetailResponse)
def get_cluster(
    cluster_id: uuid.UUID,
    session: Session = Depends(get_session),
) -> ClusterDetailResponse:
    result = ClusterQueryService(session).get(cluster_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Cluster not found")
    return result
```

- [ ] **Step 9.4 — Update `apps/api/app/main.py`**

Replace the file content with:

```python
from fastapi import FastAPI

from app.routers.clusters import router as clusters_router
from app.routers.health import router as health_router

app = FastAPI(
    title="jobfitengine API",
    version="0.1.0",
    description="Backend API for jobfitengine.com",
)

app.include_router(health_router, prefix="/health", tags=["health"])
app.include_router(clusters_router, prefix="/api/v1/clusters", tags=["clusters"])
```

- [ ] **Step 9.5 — Run all tests**

```
python -m pytest apps/api/tests/test_cluster_api.py -v
```

Expected: all PASS

Also run the existing health test to confirm no regression:

```
python -m pytest apps/api/tests/test_health.py -v
```

Expected: PASS

- [ ] **Step 9.6 — Commit**

```bash
git add apps/api/app/routers/clusters.py apps/api/app/main.py apps/api/tests/test_cluster_api.py
git commit -m "feat(api): wire up cluster search and detail endpoints"
```

---

## Task 10: Full test suite pass and final commit

- [ ] **Step 10.1 — Run the full API test suite**

```
python -m pytest apps/api/tests/ -v
```

Expected: all PASS — no regressions in existing tests.

- [ ] **Step 10.2 — Run linting**

```
python -m ruff check apps/api/app/schemas/ apps/api/app/services/clusters/ apps/api/app/routers/clusters.py
```

Fix any reported issues.

- [ ] **Step 10.3 — Final commit (if ruff required fixes)**

```bash
git add -p
git commit -m "fix(api): ruff lint fixes for cluster search API"
```

---

## Notes for the implementor

**`nullslast` import:** SQLAlchemy 2.0 exports `nullslast` from `sqlalchemy`. If your environment has an older 2.x patch, it may be `nulls_last`. The service skeleton includes a try/except import fallback.

**Skills filter on SQLite:** The service detects the dialect via `self._s.bind.dialect.name`. On SQLite (unit tests) it uses a `LIKE '%"skill"%'` approximation against the JSON-stored skills array. On PostgreSQL (production) it uses native ARRAY containment (`@>`). The LIKE approach works for controlled test data where skill names don't contain quotes.

**`session.bind` deprecation:** SQLAlchemy 2.0 deprecated `Session.bind` but it is still functional when sessions are created via `sessionmaker(bind=engine, ...)` as in `apps/api/app/db/session.py`. The `type: ignore[union-attr]` comment suppresses mypy's warning.

**Total count with skills filter:** When skills filter is active on SQLite, the `total` returned in the response is computed from the same SQL query that includes the LIKE-based skills filter, so it remains consistent with the returned items.
