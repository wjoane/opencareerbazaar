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


def test_skills_exclude_keeps_clusters_with_null_skills(db: Session) -> None:
    """A cluster with no skills contains none of the excluded skills and must survive.

    Dropping NULL-skill clusters is the separate concern of exclude_unknown=skills;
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
    stmt = service._apply_filters(
        select(JobCluster.id), ClusterFilters(skills_exclude=["django"])
    )
    sql = str(
        stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})
    )

    assert "skills IS NULL" in sql
    assert "job_clusters.skills && ARRAY['django']" in sql


def test_skills_overlap_rejected_at_validation() -> None:
    with pytest.raises(ValueError, match="overlap|same skill"):
        ClusterFilters(skills=["python"], skills_exclude=["Python"])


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


def test_salary_currency_without_period_applies_no_filter(db: Session) -> None:
    """Salary is filtered only when currency AND period are both set, so a lone
    currency is inert. The frontend strips incomplete salary before it reaches
    the API; this pins the backend contract the frontend relies on."""
    from jobfitengine_normalization.enums import SalaryPeriod

    _make_cluster(db, title="EUR", salary_currency="EUR", salary_period=SalaryPeriod.YEARLY, salary_min=Decimal("50000"))
    _make_cluster(db, title="USD", salary_currency="USD", salary_period=SalaryPeriod.YEARLY, salary_min=Decimal("60000"))
    _make_cluster(db, title="None")
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(salary_currency="EUR"))
    )

    assert sorted(c.title for c in result.items) == ["EUR", "None", "USD"]


def test_salary_period_without_currency_applies_no_filter(db: Session) -> None:
    from jobfitengine_normalization.enums import SalaryPeriod

    _make_cluster(db, title="EUR", salary_currency="EUR", salary_period=SalaryPeriod.YEARLY)
    _make_cluster(db, title="USD", salary_currency="USD", salary_period=SalaryPeriod.MONTHLY)
    db.commit()

    result = ClusterQueryService(db).search(
        ClusterSearchRequest(filters=ClusterFilters(salary_period=SalaryPeriod.YEARLY))
    )

    assert sorted(c.title for c in result.items) == ["EUR", "USD"]
