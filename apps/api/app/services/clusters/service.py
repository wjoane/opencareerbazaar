from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Text, and_, cast, func, nullslast, or_, select
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.orm import Session, selectinload

from app.models.canonical import Job
from app.models.cluster import JobCluster, JobClusterLanguage, JobClusterLocation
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
    ClusterSourcePortalSummary,
    ClusterSummary,
    IncludeUnknownField,
    LanguageFilter,
    SortDirection,
    SortField,
)
from jobfitengine_shared.enums import CEFR_ORDER, EducationLevel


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
        filtered = self._apply_filters(select(JobCluster), request.filters)

        total: int = self._s.execute(
            select(func.count()).select_from(filtered.subquery())
        ).scalar_one()

        rows = (
            self._s.execute(
                self._apply_sort(filtered, request.sort)
                .options(selectinload(JobCluster.locations))
                .limit(request.page.limit)
                .offset(request.page.offset)
            )
            .scalars()
            .all()
        )

        cluster_ids = [c.id for c in rows]
        portals_by_cluster: dict[uuid.UUID, list[ClusterSourcePortalSummary]] = {
            cid: [] for cid in cluster_ids
        }
        if cluster_ids:
            join_rows = self._s.execute(
                select(
                    Job.cluster_id,
                    IngestionPortal.portal_id,
                    IngestionPortal.name,
                    IngestionPortal.icon_filename,
                )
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
            items=[
                self._to_summary(c, portals_by_cluster.get(c.id, []))
                for c in rows
            ],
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
                portal_icon_filename=portals_by_id[j.portal_uid].icon_filename,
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
        include = set(filters.include_unknown or [])
        stmt = self._apply_enum_filters(stmt, filters, include)
        stmt = self._apply_salary_filter(stmt, filters, include)
        stmt = self._apply_location_filter(stmt, filters, include)
        stmt = self._apply_language_filter(stmt, filters, include)
        stmt = self._apply_skills_filter(stmt, filters, include)
        stmt = self._apply_skills_exclude_filter(stmt, filters)
        return stmt

    def _apply_enum_filters(
        self, stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField]
    ) -> Any:
        def enum_pred(col: Any, values: Any, field: IncludeUnknownField) -> ColumnElement[bool]:
            p: ColumnElement[bool] = col.in_(values)
            if field in include:
                p = or_(p, col.is_(None))
            return p

        if filters.employment_type:
            stmt = stmt.where(enum_pred(
                JobCluster.employment_type, filters.employment_type,
                IncludeUnknownField.EMPLOYMENT_TYPE,
            ))
        if filters.seniority:
            stmt = stmt.where(enum_pred(
                JobCluster.seniority, filters.seniority, IncludeUnknownField.SENIORITY,
            ))
        if filters.remote_policy:
            stmt = stmt.where(enum_pred(
                JobCluster.remote_policy, filters.remote_policy,
                IncludeUnknownField.REMOTE_POLICY,
            ))
        if filters.contract_term:
            stmt = stmt.where(enum_pred(
                JobCluster.contract_term, filters.contract_term,
                IncludeUnknownField.CONTRACT_TERM,
            ))
        if filters.visa_sponsorship:
            stmt = stmt.where(enum_pred(
                JobCluster.visa_sponsorship, filters.visa_sponsorship,
                IncludeUnknownField.VISA_SPONSORSHIP,
            ))
        if filters.education_min is not None:
            idx = _EDUCATION_ORDER.index(filters.education_min)
            stmt = stmt.where(enum_pred(
                JobCluster.education_min, _EDUCATION_ORDER[idx:],
                IncludeUnknownField.EDUCATION_MIN,
            ))
        return stmt

    def _apply_salary_filter(
        self, stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField]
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
        matched = and_(*currency_period, salary_range) if salary_range is not None else and_(*currency_period)
        if IncludeUnknownField.SALARY in include:
            return stmt.where(or_(matched, ~has_salary))
        return stmt.where(matched)

    def _apply_location_filter(
        self, stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField]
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
        self, stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField]
    ) -> Any:
        if not filters.languages:
            return stmt
        include_unknown = IncludeUnknownField.LANGUAGE in include
        predicate: ColumnElement[bool] = or_(
            *(
                self._language_entry_predicate(entry, include_unknown)
                for entry in filters.languages
            )
        )
        if include_unknown:
            has_any_language = (
                select(JobClusterLanguage.id)
                .where(JobClusterLanguage.cluster_id == JobCluster.id)
                .exists()
            )
            predicate = or_(predicate, ~has_any_language)
        return stmt.where(predicate)

    def _language_entry_predicate(
        self, entry: LanguageFilter, include_unknown: bool
    ) -> ColumnElement[bool]:
        conditions: list[ColumnElement[bool]] = [
            JobClusterLanguage.cluster_id == JobCluster.id,
            JobClusterLanguage.language_iso639_1 == entry.language_iso639_1,
        ]
        if entry.level is not None:
            acceptable = CEFR_ORDER[CEFR_ORDER.index(entry.level):]
            level_match: ColumnElement[bool] = JobClusterLanguage.level.in_(acceptable)
            if include_unknown:
                level_match = or_(level_match, JobClusterLanguage.level.is_(None))
            conditions.append(level_match)
        return select(JobClusterLanguage.id).where(*conditions).exists()

    def _apply_skills_filter(
        self, stmt: Any, filters: ClusterFilters, include: set[IncludeUnknownField]
    ) -> Any:
        if not filters.skills:
            return stmt
        normalized = [s.lower() for s in filters.skills]
        include_null = IncludeUnknownField.SKILLS in include
        try:
            dialect = self._s.bind.dialect.name  # type: ignore[union-attr]
        except AttributeError:
            dialect = "postgresql"
        if dialect == "postgresql":
            skills_match: ColumnElement[bool] = JobCluster.skills.contains(normalized)
            if include_null:
                skills_match = or_(skills_match, JobCluster.skills.is_(None))
            return stmt.where(skills_match)
        for skill in normalized:
            skill_match: ColumnElement[bool] = func.lower(cast(JobCluster.skills, Text)).like(f'%"{skill}"%')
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

    def _apply_skills_exclude_filter(self, stmt: Any, filters: ClusterFilters) -> Any:
        if not filters.skills_exclude:
            return stmt
        normalized_excl = [s.lower() for s in filters.skills_exclude]
        try:
            dialect = self._s.bind.dialect.name  # type: ignore[union-attr]
        except AttributeError:
            dialect = "postgresql"
        if dialect == "postgresql":
            return stmt.where(
                or_(
                    JobCluster.skills.is_(None),
                    ~JobCluster.skills.op("&&")(normalized_excl),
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

    def _apply_sort(self, stmt: Any, sort: ClusterSort) -> Any:
        col = _SORT_COLUMNS[sort.field]
        direction = col.desc() if sort.direction == SortDirection.DESC else col.asc()
        return stmt.order_by(nullslast(direction))

    def _to_summary(
        self,
        c: JobCluster,
        source_portals: list[ClusterSourcePortalSummary],
    ) -> ClusterSummary:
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
            source_portals=source_portals,
        )
