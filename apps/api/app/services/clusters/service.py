from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Text, cast, func, nullslast, or_, select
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
    ClusterSourcePortalSummary,
    ClusterSummary,
    ExcludeUnknownField,
    SortDirection,
    SortField,
)
from jobfitengine_normalization.enums import EducationLevel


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
        if filters.skills_exclude:
            normalized_excl = [s.lower() for s in filters.skills_exclude]
            try:
                dialect = self._s.bind.dialect.name  # type: ignore[union-attr]
            except AttributeError:
                dialect = "postgresql"
            if dialect == "postgresql":
                stmt = stmt.where(
                    or_(
                        JobCluster.skills.is_(None),
                        ~JobCluster.skills.op("&&")(normalized_excl),
                    )
                )
            else:
                for skill in normalized_excl:
                    stmt = stmt.where(
                        or_(
                            JobCluster.skills.is_(None),
                            ~func.lower(cast(JobCluster.skills, Text)).like(f'%"{skill}"%'),
                        )
                    )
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
                            cast(JobCluster.skills, Text) != "null",
                            func.length(cast(JobCluster.skills, Text)) > 2,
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
