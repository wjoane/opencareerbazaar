"""Read-only aggregate queries behind the admin pipeline dashboard (M24).

Portal and run scoping for the downstream stages is derived via joins
rather than denormalized ``run_uid`` columns on the outbox tables:

* ``normalizer_jobs`` reach their run through ``raw_snapshot_uid`` ->
  ``raw_listing_snapshots.run_uid``;
* ``dedup_jobs`` go ``job_version_id`` -> ``job_versions`` (-> ``jobs``
  for the portal, -> snapshot for the run);
* ``enhancer_jobs`` are keyed on cross-portal clusters, so a portal/run
  filter counts jobs whose cluster has at least one member job from that
  portal/run ("clusters touching the portal") — the same cluster may
  legitimately appear under two portals.
"""

from __future__ import annotations

import uuid

from sqlalchemy import Select, exists, func, select
from sqlalchemy.orm import Session

from app.models.cluster import DedupJob
from app.models.canonical import Job, JobVersion
from app.models.enhancement import EnhancerJob
from app.models.ingestion import (
    IngestionPortal,
    IngestionRun,
    NormalizerJob,
    RawListingSnapshot,
    ScrapeJob,
    SourceListingRef,
)
from app.schemas.admin import (
    PageStat,
    PipelineSummaryResponse,
    PortalSummary,
    RunPagesResponse,
    RunSummary,
)


class PipelineStatsService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def stage_summaries(
        self,
        portal_uid: uuid.UUID | None = None,
        run_uid: uuid.UUID | None = None,
    ) -> PipelineSummaryResponse:
        return PipelineSummaryResponse(
            listing_statuses=self._counts(self._listing_query(portal_uid, run_uid)),
            run_statuses=self._counts(self._run_query(portal_uid, run_uid)),
            scrape_statuses=self._counts(self._scrape_query(portal_uid, run_uid)),
            normalizer_statuses=self._counts(self._normalizer_query(portal_uid, run_uid)),
            dedup_statuses=self._counts(self._dedup_query(portal_uid, run_uid)),
            enhancer_statuses=self._counts(self._enhancer_query(portal_uid, run_uid)),
        )

    def portals(self) -> list[PortalSummary]:
        latest = (
            select(
                IngestionRun.portal_uid,
                IngestionRun.status,
                IngestionRun.started_at,
                func.row_number()
                .over(
                    partition_by=IngestionRun.portal_uid,
                    order_by=IngestionRun.started_at.desc(),
                )
                .label("rn"),
            )
        ).subquery()
        rows = self._session.execute(
            select(IngestionPortal, latest.c.status, latest.c.started_at)
            .outerjoin(
                latest,
                (latest.c.portal_uid == IngestionPortal.id) & (latest.c.rn == 1),
            )
            .order_by(IngestionPortal.portal_id)
        ).all()
        return [
            PortalSummary(
                id=portal.id,
                portal_id=portal.portal_id,
                name=portal.name,
                enabled=portal.enabled,
                last_run_status=status,
                last_run_started_at=started_at,
            )
            for portal, status, started_at in rows
        ]

    def runs(self, portal_uid: uuid.UUID) -> list[RunSummary]:
        rows = self._session.scalars(
            select(IngestionRun)
            .where(IngestionRun.portal_uid == portal_uid)
            .order_by(IngestionRun.started_at.desc())
        ).all()
        return [
            RunSummary(
                id=run.id,
                mode=run.mode,
                status=run.status,
                started_at=run.started_at,
                completed_at=run.completed_at,
                error=run.error,
                listings_discovered=run.listings_discovered,
                listings_scraped=run.listings_scraped,
                listings_partial=run.listings_partial,
                listings_failed=run.listings_failed,
                listings_enqueued=run.listings_enqueued,
                pages_crawled=run.pages_crawled,
            )
            for run in rows
        ]

    def run_pages(self, run_uid: uuid.UUID) -> RunPagesResponse | None:
        run = self._session.get(IngestionRun, run_uid)
        if run is None:
            return None
        return RunPagesResponse(
            run_id=run.id,
            pages=[PageStat(**entry) for entry in (run.page_stats or [])],
        )

    def _counts(self, query: Select[tuple[str, int]]) -> dict[str, int]:
        return {str(status): count for status, count in self._session.execute(query)}

    @staticmethod
    def _listing_query(
        portal_uid: uuid.UUID | None, run_uid: uuid.UUID | None
    ) -> Select[tuple[str, int]]:
        query = select(SourceListingRef.status, func.count()).group_by(
            SourceListingRef.status
        )
        if portal_uid is not None:
            query = query.where(SourceListingRef.portal_uid == portal_uid)
        if run_uid is not None:
            query = query.where(
                SourceListingRef.id.in_(
                    select(ScrapeJob.source_listing_ref_uid).where(
                        ScrapeJob.run_uid == run_uid
                    )
                )
            )
        return query

    @staticmethod
    def _run_query(
        portal_uid: uuid.UUID | None, run_uid: uuid.UUID | None
    ) -> Select[tuple[str, int]]:
        query = select(IngestionRun.status, func.count()).group_by(IngestionRun.status)
        if portal_uid is not None:
            query = query.where(IngestionRun.portal_uid == portal_uid)
        if run_uid is not None:
            query = query.where(IngestionRun.id == run_uid)
        return query

    @staticmethod
    def _scrape_query(
        portal_uid: uuid.UUID | None, run_uid: uuid.UUID | None
    ) -> Select[tuple[str, int]]:
        query = select(ScrapeJob.status, func.count()).group_by(ScrapeJob.status)
        if portal_uid is not None:
            query = query.where(ScrapeJob.portal_uid == portal_uid)
        if run_uid is not None:
            query = query.where(ScrapeJob.run_uid == run_uid)
        return query

    @staticmethod
    def _normalizer_query(
        portal_uid: uuid.UUID | None, run_uid: uuid.UUID | None
    ) -> Select[tuple[str, int]]:
        query = select(NormalizerJob.status, func.count()).group_by(
            NormalizerJob.status
        )
        if portal_uid is not None:
            query = query.where(NormalizerJob.portal_uid == portal_uid)
        if run_uid is not None:
            query = query.join(
                RawListingSnapshot,
                NormalizerJob.raw_snapshot_uid == RawListingSnapshot.id,
            ).where(RawListingSnapshot.run_uid == run_uid)
        return query

    @staticmethod
    def _dedup_query(
        portal_uid: uuid.UUID | None, run_uid: uuid.UUID | None
    ) -> Select[tuple[str, int]]:
        query = select(DedupJob.status, func.count()).group_by(DedupJob.status)
        if portal_uid is not None or run_uid is not None:
            query = query.join(JobVersion, DedupJob.job_version_id == JobVersion.id)
        if portal_uid is not None:
            query = query.join(Job, JobVersion.job_id == Job.id).where(
                Job.portal_uid == portal_uid
            )
        if run_uid is not None:
            query = query.join(
                RawListingSnapshot,
                JobVersion.raw_snapshot_uid == RawListingSnapshot.id,
            ).where(RawListingSnapshot.run_uid == run_uid)
        return query

    @staticmethod
    def _enhancer_query(
        portal_uid: uuid.UUID | None, run_uid: uuid.UUID | None
    ) -> Select[tuple[str, int]]:
        query = select(EnhancerJob.status, func.count()).group_by(EnhancerJob.status)
        if portal_uid is not None:
            query = query.where(
                exists().where(
                    (Job.cluster_id == EnhancerJob.cluster_id)
                    & (Job.portal_uid == portal_uid)
                )
            )
        if run_uid is not None:
            query = query.where(
                exists()
                .where(Job.cluster_id == EnhancerJob.cluster_id)
                .where(JobVersion.job_id == Job.id)
                .where(RawListingSnapshot.id == JobVersion.raw_snapshot_uid)
                .where(RawListingSnapshot.run_uid == run_uid)
            )
        return query
