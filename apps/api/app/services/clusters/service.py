from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, nullslast, select
from sqlalchemy.orm import Session, selectinload

from app.models.canonical import Job
from app.models.cluster import JobCluster
from app.models.ingestion import IngestionPortal
from app.schemas.clusters import (
    ClusterDetailResponse,
    ClusterFilters,
    ClusterLanguageDetail,
    ClusterLocationDetail,
    ClusterMemberJob,
    ClusterPortalsResponse,
    ClusterSearchRequest,
    ClusterSearchResponse,
    ClusterSort,
    ClusterSourcePortalSummary,
    SortDirection,
    SortField,
)
from app.services.clusters.filters import apply_cluster_filters, session_dialect
from app.services.clusters.summaries import load_source_portals, to_cluster_summary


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
        portals_by_cluster = load_source_portals(self._s, cluster_ids)

        return ClusterSearchResponse(
            total=total,
            limit=request.page.limit,
            offset=request.page.offset,
            items=[
                to_cluster_summary(c, portals_by_cluster.get(c.id, []))
                for c in rows
            ],
        )

    def portals(self) -> ClusterPortalsResponse:
        """Return the portals that at least one listed job comes from, by name."""
        with_jobs = select(Job.portal_uid).where(Job.cluster_id.is_not(None))
        rows = self._s.scalars(
            select(IngestionPortal)
            .where(IngestionPortal.id.in_(with_jobs))
            .order_by(IngestionPortal.name)
        )
        return ClusterPortalsResponse(
            portals=[
                ClusterSourcePortalSummary(
                    portal_id=p.portal_id,
                    portal_name=p.name,
                    portal_icon_filename=p.icon_filename,
                )
                for p in rows
            ]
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
        """Delegate to the module-level :func:`apply_cluster_filters`.

        Kept as a thin instance method so callers that already hold a service can
        filter without resolving the dialect themselves; dispatch and other
        session-free callers use ``apply_cluster_filters`` directly.
        """
        return apply_cluster_filters(
            stmt, filters, dialect=session_dialect(self._s)
        )

    def _apply_sort(self, stmt: Any, sort: ClusterSort) -> Any:
        col = _SORT_COLUMNS[sort.field]
        direction = col.desc() if sort.direction == SortDirection.DESC else col.asc()
        return stmt.order_by(nullslast(direction))
