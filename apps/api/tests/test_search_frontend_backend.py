"""Backend tests for M6 (search frontend) additive API changes."""

from __future__ import annotations

import pytest
from decimal import Decimal
from sqlalchemy.orm import Session

from app.schemas.clusters import (
    ClusterFilters,
    ClusterSearchRequest,
    IncludeUnknownField,
)
from app.services.clusters.service import ClusterQueryService
from opencareerbazaar_shared.enums import EmploymentType, Seniority

from tests.test_cluster_api import _make_cluster  # reuse helper; db fixture from conftest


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


def test_skills_exclude_keeps_clusters_with_null_skills(db: Session) -> None:
    """A cluster with no skills contains none of the excluded skills and must survive.

    Dropping NULL-skill clusters is the separate concern of include_unknown=skills being absent;
    skills_exclude must not conflate the two. (Contract guard: on SQLite a NULL skills
    value is stored as the JSON string 'null', so this stays green here either way;
    the Postgres-only divergence is pinned by the compile test below.)
    """
    _make_cluster(db, title="HasExcluded", skills=["python", "django"])
    _make_cluster(db, title="HasOther", skills=["python"])
    _make_cluster(db, title="NullSkills")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(skills_exclude=["django"]))
    )

    titles = sorted(c.title for c in result.items)
    assert titles == ["HasOther", "NullSkills"]


def test_skills_exclude_guards_null_skills_on_postgresql() -> None:
    """On PostgreSQL `NOT (skills && ARRAY[...])` evaluates to NULL when skills is NULL,
    which silently drops those clusters. The predicate must guard NULL explicitly.

    This regression is not observable on the SQLite test dialect, so it is pinned by
    compiling the filter against the PostgreSQL dialect and asserting the NULL guard.
    """
    from sqlalchemy import select
    from sqlalchemy.dialects import postgresql

    from app.models.cluster import JobCluster

    service = ClusterQueryService(None)  # type: ignore[arg-type]
    stmt = service._apply_filters(select(JobCluster.id), ClusterFilters(skills_exclude=["django"]))
    sql = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))

    assert "skills IS NULL" in sql
    assert "lower(CAST(job_clusters.skills AS TEXT))" in sql
    assert "&& ARRAY['django']" in sql


def test_skills_overlap_rejected_at_validation() -> None:
    with pytest.raises(ValueError, match="overlap|same skill"):
        ClusterFilters(skills=["python"], skills_exclude=["Python"])


def test_value_filter_excludes_unknown_by_default(db: Session) -> None:
    _make_cluster(db, title="FT", employment_type=EmploymentType.FULL_TIME)
    _make_cluster(db, title="Unknown")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(employment_type=[EmploymentType.FULL_TIME]))
    )
    assert [c.title for c in result.items] == ["FT"]


def test_include_unknown_with_value_filter(db: Session) -> None:
    _make_cluster(db, title="FT", employment_type=EmploymentType.FULL_TIME)
    _make_cluster(db, title="Unknown")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                employment_type=[EmploymentType.FULL_TIME],
                include_unknown=[IncludeUnknownField.EMPLOYMENT_TYPE],
            )
        )
    )
    assert {c.title for c in result.items} == {"FT", "Unknown"}


def test_value_filter_excludes_unknown_multiple_fields(db: Session) -> None:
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
                employment_type=[EmploymentType.FULL_TIME],
                seniority=[Seniority.SENIOR],
            )
        )
    )
    assert [c.title for c in result.items] == ["Full"]


def test_value_filter_excludes_unknown_education_min(db: Session) -> None:
    from opencareerbazaar_shared.enums import EducationLevel

    _make_cluster(db, title="Has Edu", education_min=EducationLevel.BACHELOR)
    _make_cluster(db, title="No Edu")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(education_min=EducationLevel.BACHELOR))
    )
    assert [c.title for c in result.items] == ["Has Edu"]


def test_value_filter_excludes_unknown_salary(db: Session) -> None:
    _make_cluster(
        db,
        title="Matching",
        salary_min=Decimal("50000"),
        salary_currency="EUR",
        salary_period="yearly",
    )
    _make_cluster(db, title="No salary")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(salary_currency="EUR", salary_period="yearly"))
    )
    assert [c.title for c in result.items] == ["Matching"]


def test_include_unknown_salary(db: Session) -> None:
    _make_cluster(
        db,
        title="Matching",
        salary_min=Decimal("50000"),
        salary_currency="EUR",
        salary_period="yearly",
    )
    _make_cluster(db, title="No salary")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                salary_currency="EUR",
                salary_period="yearly",
                include_unknown=[IncludeUnknownField.SALARY],
            )
        )
    )
    titles = sorted(c.title for c in result.items)
    assert titles == ["Matching", "No salary"]


def test_value_filter_excludes_unknown_country(db: Session) -> None:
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
        ClusterSearchRequest(filters=ClusterFilters(country_iso2=["BE"]))
    )
    assert [c.title for c in result.items] == ["With country"]


def test_include_unknown_country(db: Session) -> None:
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
            filters=ClusterFilters(
                country_iso2=["BE"],
                include_unknown=[IncludeUnknownField.COUNTRY],
            )
        )
    )
    titles = sorted(c.title for c in result.items)
    assert titles == ["No country", "No location", "With country"]


def test_value_filter_excludes_unknown_skills(db: Session) -> None:
    _make_cluster(db, title="With skills", skills=["python"])
    _make_cluster(db, title="Null skills")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(skills=["python"]))
    )
    assert [c.title for c in result.items] == ["With skills"]


def test_include_unknown_skills(db: Session) -> None:
    _make_cluster(db, title="With skills", skills=["python"])
    _make_cluster(db, title="Null skills")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(
            filters=ClusterFilters(
                skills=["python"],
                include_unknown=[IncludeUnknownField.SKILLS],
            )
        )
    )
    titles = sorted(c.title for c in result.items)
    assert titles == ["Null skills", "With skills"]


def test_salary_currency_without_period_applies_no_filter(db: Session) -> None:
    """Salary is filtered only when currency AND period are both set, so a lone
    currency is inert. The frontend strips incomplete salary before it reaches
    the API; this pins the backend contract the frontend relies on."""
    from opencareerbazaar_shared.enums import SalaryPeriod

    _make_cluster(
        db,
        title="EUR",
        salary_currency="EUR",
        salary_period=SalaryPeriod.YEARLY,
        salary_min=Decimal("50000"),
    )
    _make_cluster(
        db,
        title="USD",
        salary_currency="USD",
        salary_period=SalaryPeriod.YEARLY,
        salary_min=Decimal("60000"),
    )
    _make_cluster(db, title="None")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(salary_currency="EUR"))
    )

    assert sorted(c.title for c in result.items) == ["EUR", "None", "USD"]


def test_salary_period_without_currency_applies_no_filter(db: Session) -> None:
    from opencareerbazaar_shared.enums import SalaryPeriod

    _make_cluster(db, title="EUR", salary_currency="EUR", salary_period=SalaryPeriod.YEARLY)
    _make_cluster(db, title="USD", salary_currency="USD", salary_period=SalaryPeriod.MONTHLY)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(salary_period=SalaryPeriod.YEARLY))
    )

    assert sorted(c.title for c in result.items) == ["EUR", "USD"]
