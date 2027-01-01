"""Reusable ``JobCluster`` filter predicates, dialect-aware but session-free.

``apply_cluster_filters`` translates a :class:`ClusterFilters` document into
``WHERE`` clauses on any ``select(JobCluster...)`` statement. It is a pure move
of the predicate logic that used to live on ``ClusterQueryService`` so that both
cluster search and match-scoring dispatch (M27) share one filter implementation.

The skills predicates branch on the SQL dialect (PostgreSQL array operators vs.
a JSON-text ``LIKE`` fallback on the sqlite test schema). The dialect is passed
in explicitly rather than read from a bound session, keeping this module free of
any session dependency; callers resolve it once via :func:`session_dialect`.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Text, and_, cast, func, or_, select
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.models.canonical import Job
from app.models.cluster import JobCluster, JobClusterLanguage, JobClusterLocation
from app.models.ingestion import IngestionPortal
from app.schemas.clusters import (
    ClusterFilters,
    IncludeUnknownField,
    LanguageFilter,
)
from opencareerbazaar_shared.enums import CEFR_ORDER, EDUCATION_ORDER


def session_dialect(session: Session) -> str:
    """Return the bound dialect name, defaulting to ``postgresql``.

    An unbound session (or one whose bind cannot report a dialect) falls back to
    the production dialect so callers never crash on introspection.
    """
    try:
        return session.bind.dialect.name  # type: ignore[union-attr]
    except AttributeError:
        return "postgresql"


def apply_cluster_filters(stmt: Any, filters: ClusterFilters | None, *, dialect: str) -> Any:
    """Apply every populated clause of *filters* to *stmt* and return it.

    ``dialect`` selects the skills-predicate implementation; pass the name from
    :func:`session_dialect`. A ``None`` or empty filter leaves *stmt* unchanged.
    """
    if not filters:
        return stmt
    include = set(filters.include_unknown or [])
    stmt = _apply_keywords_filter(stmt, filters)
    stmt = _apply_portal_filter(stmt, filters)
    stmt = _apply_enum_filters(stmt, filters, include)
    stmt = _apply_salary_filter(stmt, filters, include)
    stmt = _apply_location_filter(stmt, filters, include)
    stmt = _apply_language_filter(stmt, filters, include)
    stmt = _apply_skills_filter(stmt, filters, include, dialect)
    stmt = _apply_skills_exclude_filter(stmt, filters, dialect)
    return stmt


def _apply_keywords_filter(stmt: Any, filters: ClusterFilters) -> Any:
    """Keep clusters whose title or description contains every word, in any case."""
    for word in (filters.q or "").split():
        stmt = stmt.where(
            or_(
                JobCluster.title.icontains(word, autoescape=True),
                JobCluster.description_plain.icontains(word, autoescape=True),
            )
        )
    return stmt


def _apply_portal_filter(stmt: Any, filters: ClusterFilters) -> Any:
    """Keep clusters with at least one member job from the given portals."""
    if not filters.portal_ids:
        return stmt
    return stmt.where(
        JobCluster.id.in_(
            select(Job.cluster_id)
            .join(IngestionPortal, IngestionPortal.id == Job.portal_uid)
            .where(IngestionPortal.portal_id.in_(filters.portal_ids))
            .where(Job.cluster_id.is_not(None))
        )
    )


def _apply_enum_filters(
    stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField]
) -> Any:
    def enum_pred(col: Any, values: Any, field: IncludeUnknownField) -> ColumnElement[bool]:
        p: ColumnElement[bool] = col.in_(values)
        if field in include:
            p = or_(p, col.is_(None))
        return p

    if filters.employment_type:
        stmt = stmt.where(
            enum_pred(
                JobCluster.employment_type,
                filters.employment_type,
                IncludeUnknownField.EMPLOYMENT_TYPE,
            )
        )
    if filters.seniority:
        stmt = stmt.where(
            enum_pred(
                JobCluster.seniority,
                filters.seniority,
                IncludeUnknownField.SENIORITY,
            )
        )
    if filters.remote_policy:
        stmt = stmt.where(
            enum_pred(
                JobCluster.remote_policy,
                filters.remote_policy,
                IncludeUnknownField.REMOTE_POLICY,
            )
        )
    if filters.contract_term:
        stmt = stmt.where(
            enum_pred(
                JobCluster.contract_term,
                filters.contract_term,
                IncludeUnknownField.CONTRACT_TERM,
            )
        )
    if filters.visa_sponsorship:
        stmt = stmt.where(
            enum_pred(
                JobCluster.visa_sponsorship,
                filters.visa_sponsorship,
                IncludeUnknownField.VISA_SPONSORSHIP,
            )
        )
    if filters.education_min is not None:
        idx = EDUCATION_ORDER.index(filters.education_min)
        stmt = stmt.where(
            enum_pred(
                JobCluster.education_min,
                EDUCATION_ORDER[idx:],
                IncludeUnknownField.EDUCATION_MIN,
            )
        )
    return stmt


def _apply_salary_filter(
    stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField]
) -> Any:
    if not (filters.salary_currency and filters.salary_period):
        return stmt
    has_salary = or_(
        JobCluster.salary_min.is_not(None),
        JobCluster.salary_max.is_not(None),
    )
    currency_period = (
        JobCluster.salary_currency == filters.salary_currency,
        JobCluster.salary_period == filters.salary_period,
    )
    salary_range: ColumnElement[bool] | None = None
    if filters.salary_min is not None:
        salary_range = JobCluster.salary_min >= filters.salary_min
        if filters.salary_max is not None:
            salary_range = salary_range & (JobCluster.salary_max <= filters.salary_max)
    elif filters.salary_max is not None:
        salary_range = JobCluster.salary_max <= filters.salary_max
    matched = (
        and_(*currency_period, salary_range) if salary_range is not None else and_(*currency_period)
    )
    if IncludeUnknownField.SALARY in include:
        return stmt.where(or_(matched, ~has_salary))
    return stmt.where(matched)


def _apply_location_filter(
    stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField]
) -> Any:
    if not filters.country_iso2:
        return stmt
    has_matching_country = (
        select(JobClusterLocation.id)
        .where(
            JobClusterLocation.cluster_id == JobCluster.id,
            JobClusterLocation.country_iso2.in_(filters.country_iso2),
        )
        .exists()
    )
    if IncludeUnknownField.COUNTRY in include:
        has_any_country = (
            select(JobClusterLocation.id)
            .where(
                JobClusterLocation.cluster_id == JobCluster.id,
                JobClusterLocation.country_iso2.is_not(None),
            )
            .exists()
        )
        return stmt.where(or_(has_matching_country, ~has_any_country))
    return stmt.where(has_matching_country)


def _apply_language_filter(
    stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField]
) -> Any:
    if not filters.languages:
        return stmt
    include_unknown = IncludeUnknownField.LANGUAGE in include
    predicate: ColumnElement[bool] = or_(
        *(_language_entry_predicate(entry, include_unknown) for entry in filters.languages)
    )
    if include_unknown:
        has_any_language = (
            select(JobClusterLanguage.id)
            .where(JobClusterLanguage.cluster_id == JobCluster.id)
            .exists()
        )
        predicate = or_(predicate, ~has_any_language)
    return stmt.where(predicate)


def _language_entry_predicate(entry: LanguageFilter, include_unknown: bool) -> ColumnElement[bool]:
    conditions: list[ColumnElement[bool]] = [
        JobClusterLanguage.cluster_id == JobCluster.id,
        JobClusterLanguage.language_iso639_1 == entry.language_iso639_1,
    ]
    if entry.level is not None:
        acceptable = CEFR_ORDER[CEFR_ORDER.index(entry.level) :]
        level_match: ColumnElement[bool] = JobClusterLanguage.level.in_(acceptable)
        if include_unknown:
            level_match = or_(level_match, JobClusterLanguage.level.is_(None))
        conditions.append(level_match)
    return select(JobClusterLanguage.id).where(*conditions).exists()


def _lowered_skills() -> ColumnElement[Any]:
    """``job_clusters.skills`` in lower case, as a PostgreSQL array.

    Skills keep the spelling they are displayed with, so matching lowers both sides.
    """
    return cast(func.lower(cast(JobCluster.skills, Text)), ARRAY(Text))


def _apply_skills_filter(
    stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField], dialect: str
) -> Any:
    if not filters.skills:
        return stmt
    normalized = [s.lower() for s in filters.skills]
    include_null = IncludeUnknownField.SKILLS in include
    if dialect == "postgresql":
        skills_match: ColumnElement[bool] = _lowered_skills().contains(normalized)
        if include_null:
            skills_match = or_(skills_match, JobCluster.skills.is_(None))
        return stmt.where(skills_match)
    for skill in normalized:
        skill_match: ColumnElement[bool] = func.lower(cast(JobCluster.skills, Text)).like(
            f'%"{skill}"%'
        )
        if include_null:
            skill_match = or_(
                skill_match,
                or_(
                    cast(JobCluster.skills, Text) == "null",
                    func.length(cast(JobCluster.skills, Text)) <= 2,
                ),
            )
        stmt = stmt.where(skill_match)
    return stmt


def _apply_skills_exclude_filter(stmt: Any, filters: ClusterFilters, dialect: str) -> Any:
    if not filters.skills_exclude:
        return stmt
    normalized_excl = [s.lower() for s in filters.skills_exclude]
    if dialect == "postgresql":
        return stmt.where(
            or_(
                JobCluster.skills.is_(None),
                ~_lowered_skills().overlap(normalized_excl),
            )
        )
    for skill in normalized_excl:
        stmt = stmt.where(
            or_(
                JobCluster.skills.is_(None),
                ~func.lower(cast(JobCluster.skills, Text)).like(f'%"{skill}"%'),
            )
        )
    return stmt
