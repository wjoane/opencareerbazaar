from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.main import app
from app.models.canonical import Company, Job
from app.models.cluster import JobCluster, JobClusterLanguage, JobClusterLocation
from app.models.ingestion import IngestionPortal, SourceListingRef
from app.schemas.clusters import (
    ClusterFilters,
    ClusterPage,
    ClusterSearchRequest,
    ClusterSort,
    IncludeUnknownField,
    LanguageFilter,
    SortDirection,
    SortField,
)
from app.services.clusters.service import ClusterQueryService
from opencareerbazaar_shared.enums import (
    CefrLevel,
    EducationLevel,
    EmploymentType,
    JobStatus,
    LanguageRequirement,
    RemotePolicy,
    SalaryPeriod,
    Seniority,
)
from _support import create_authenticated_client


def test_schemas_importable() -> None:
    req = ClusterSearchRequest()
    assert req.page.limit == 20
    assert req.page.offset == 0
    assert req.sort.field == SortField.CREATED_AT
    assert req.sort.direction == SortDirection.DESC


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _make_cluster(session: Session, **kwargs: object) -> JobCluster:
    from opencareerbazaar_deduplication import MatchReason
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


# Task 3 — Pagination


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


# Task 4 — Enum filters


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


# Task 5 — Salary and education filters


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


# Task 6 — Location and skills filters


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


def _titles(db: Session, filters: ClusterFilters) -> set[str]:
    page = ClusterQueryService(db).search(ClusterSearchRequest(filters=filters))
    return {item.title for item in page.items}


def test_filter_keywords_finds_every_word_in_title_or_description(db: Session) -> None:
    _make_cluster(db, title="Python Engineer", description_plain="Work with Kafka.")
    _make_cluster(db, title="Python Teacher", description_plain="Teach children.")
    _make_cluster(db, title="Sales Lead", description_plain=None)
    db.commit()

    assert _titles(db, ClusterFilters(q="python")) == {"Python Engineer", "Python Teacher"}
    assert _titles(db, ClusterFilters(q=" KAFKA  engineer ")) == {"Python Engineer"}
    assert _titles(db, ClusterFilters(q="%")) == set()
    assert len(_titles(db, ClusterFilters(q="  "))) == 3


def test_filter_portals_and_portal_list(db: Session) -> None:
    company = _make_company(db)
    remote = _make_portal(db, portal_id="remotive", name="Remotive")
    lever = _make_portal(db, portal_id="lever", name="Lever")
    _make_portal(db, portal_id="unused", name="Unused")
    both = _make_cluster(db, title="On both")
    only_lever = _make_cluster(db, title="On Lever")
    _make_job(db, cluster=both, portal=remote, company=company, url="https://a.example/1")
    _make_job(db, cluster=both, portal=lever, company=company, url="https://a.example/2")
    _make_job(db, cluster=only_lever, portal=lever, company=company, url="https://a.example/3")
    db.commit()

    assert _titles(db, ClusterFilters(portal_ids=["remotive"])) == {"On both"}
    assert _titles(db, ClusterFilters(portal_ids=["remotive", "lever"])) == {"On both", "On Lever"}
    portals = ClusterQueryService(db).portals().portals
    assert [p.portal_name for p in portals] == ["Lever", "Remotive"]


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


def test_filter_skills_ignores_case(db: Session) -> None:
    _make_cluster(db, title="Python Dev", skills=["Python", "React Native"])
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(skills=["python", "react native"]))
    )
    assert [c.title for c in result.items] == ["Python Dev"]


def test_filter_skills_partial_match_excluded(db: Session) -> None:
    _make_cluster(db, title="Python Only", skills=["python"])
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(skills=["python", "fastapi"]))
    )

    assert result.total == 0


# Language filter (M26-T4)


def _make_language(
    session: Session,
    *,
    cluster: JobCluster,
    iso: str,
    level: CefrLevel | None,
) -> JobClusterLanguage:
    language = JobClusterLanguage(
        cluster_id=cluster.id,
        language_iso639_1=iso,
        level=level,
        requirement=LanguageRequirement.REQUIRED,
        raw_text=f"{iso} {level or ''}".strip(),
    )
    session.add(language)
    session.flush()
    return language


def test_filter_language_level_ordering(db: Session) -> None:
    c_c1 = _make_cluster(db, title="C1")
    c_native = _make_cluster(db, title="Native")
    c_a2 = _make_cluster(db, title="A2")
    _make_language(db, cluster=c_c1, iso="de", level=CefrLevel.C1)
    _make_language(db, cluster=c_native, iso="de", level=CefrLevel.NATIVE)
    _make_language(db, cluster=c_a2, iso="de", level=CefrLevel.A2)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                languages=[LanguageFilter(language_iso639_1="de", level=CefrLevel.B2)]
            )
        )
    )

    assert {item.title for item in result.items} == {"C1", "Native"}


def test_filter_language_wrong_code_excluded(db: Session) -> None:
    c_de = _make_cluster(db, title="German")
    c_fr = _make_cluster(db, title="French")
    _make_language(db, cluster=c_de, iso="de", level=CefrLevel.C1)
    _make_language(db, cluster=c_fr, iso="fr", level=CefrLevel.C1)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                languages=[LanguageFilter(language_iso639_1="de", level=CefrLevel.B2)]
            )
        )
    )

    assert {item.title for item in result.items} == {"German"}


def test_filter_language_code_only_matches_any_level(db: Session) -> None:
    c_a2 = _make_cluster(db, title="A2")
    c_native = _make_cluster(db, title="Native")
    c_null = _make_cluster(db, title="Null Level")
    c_other = _make_cluster(db, title="Other Lang")
    _make_language(db, cluster=c_a2, iso="en", level=CefrLevel.A2)
    _make_language(db, cluster=c_native, iso="en", level=CefrLevel.NATIVE)
    _make_language(db, cluster=c_null, iso="en", level=None)
    _make_language(db, cluster=c_other, iso="fr", level=CefrLevel.C1)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                languages=[LanguageFilter(language_iso639_1="en")]
            )
        )
    )

    assert {item.title for item in result.items} == {"A2", "Native", "Null Level"}


def test_filter_language_null_level_excluded_when_level_requested(db: Session) -> None:
    c_null = _make_cluster(db, title="Null Level")
    c_c1 = _make_cluster(db, title="C1")
    _make_language(db, cluster=c_null, iso="en", level=None)
    _make_language(db, cluster=c_c1, iso="en", level=CefrLevel.C1)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                languages=[LanguageFilter(language_iso639_1="en", level=CefrLevel.B2)]
            )
        )
    )

    assert {item.title for item in result.items} == {"C1"}


def test_filter_language_null_level_matched_with_include_unknown(db: Session) -> None:
    c_null = _make_cluster(db, title="Null Level")
    c_a2 = _make_cluster(db, title="A2")
    _make_language(db, cluster=c_null, iso="en", level=None)
    _make_language(db, cluster=c_a2, iso="en", level=CefrLevel.A2)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                languages=[LanguageFilter(language_iso639_1="en", level=CefrLevel.B2)],
                include_unknown=[IncludeUnknownField.LANGUAGE],
            )
        )
    )

    assert {item.title for item in result.items} == {"Null Level"}


def test_filter_language_no_rows_only_with_include_unknown(db: Session) -> None:
    c_none = _make_cluster(db, title="No Languages")
    c_en = _make_cluster(db, title="Has English")
    _make_language(db, cluster=c_en, iso="en", level=CefrLevel.C1)
    db.commit()

    without_unknown = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                languages=[LanguageFilter(language_iso639_1="en", level=CefrLevel.B2)]
            )
        )
    )
    assert {item.title for item in without_unknown.items} == {"Has English"}

    with_unknown = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                languages=[LanguageFilter(language_iso639_1="en", level=CefrLevel.B2)],
                include_unknown=[IncludeUnknownField.LANGUAGE],
            )
        )
    )
    assert {item.title for item in with_unknown.items} == {"No Languages", "Has English"}
    assert c_none.title == "No Languages"


def test_filter_language_multi_language_or(db: Session) -> None:
    c_de = _make_cluster(db, title="German")
    c_fr = _make_cluster(db, title="French")
    c_es = _make_cluster(db, title="Spanish")
    _make_language(db, cluster=c_de, iso="de", level=CefrLevel.C1)
    _make_language(db, cluster=c_fr, iso="fr", level=CefrLevel.C1)
    _make_language(db, cluster=c_es, iso="es", level=CefrLevel.C1)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                languages=[
                    LanguageFilter(language_iso639_1="de", level=CefrLevel.B2),
                    LanguageFilter(language_iso639_1="fr", level=CefrLevel.B2),
                ]
            )
        )
    )

    assert {item.title for item in result.items} == {"German", "French"}


# Task 7 — Sort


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


# Task 8 — Detail endpoint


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
    from opencareerbazaar_shared.enums import LanguageRequirement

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


# Task 9 — HTTP layer


@pytest.fixture()
def test_client(db: Session) -> TestClient:
    """Create an authenticated TestClient with a regular user session."""
    client = create_authenticated_client(db, email="test@example.com")
    try:
        yield client
    finally:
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
        portal = _make_portal(db, portal_id=f"p-cap-{i}", name=f"P{i}")
        _make_job(db, cluster=cluster, portal=portal, company=company, url=f"https://x/{i}")
    db.commit()

    result = ClusterQueryService(db).search(ClusterSearchRequest())
    assert len(result.items[0].source_portals) == 5
