# apps/api/app/services/deduplication/service.py
"""Cluster persistence service.

Drives the tiered matcher, the merge strategy, and writes the cluster
row + child rows. Mirrors NormalizationService's "flush-only, caller
commits" contract — the Celery task owns the transaction lifecycle.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    canonical,
    cluster as cluster_models,
    enhancement as enhancement_models,
    ingestion as ing,
)
from app.services.deduplication.matchers import TieredMatcher
from opencareerbazaar_deduplication import (
    ClusterCanonicalView,
    ClusterLanguageRow,
    ClusterLocationRow,
    ClusterMember,
    DedupJobStatus,
    MatchReason,
    MergeStrategy,
    RecencyFillStrategy,
)
from opencareerbazaar_shared.logging import Logger, get_logger
from opencareerbazaar_normalization import NormalizationStatus


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class DeduplicationService:
    """Stateless service. Flushes for normal paths; commits on failure.

    On the happy path the service only flushes — the caller owns the
    transaction lifecycle and must commit or roll back. On exception the
    service commits the FAILED outbox state before re-raising, so the
    failure bookkeeping survives a subsequent caller rollback.
    """

    _loggers: dict[str, Logger] = {}

    def __init__(
        self,
        session: Session,
        *,
        merge_strategy: MergeStrategy | None = None,
        matcher: TieredMatcher | None = None,
    ) -> None:
        self._s = session
        self._merge = merge_strategy or RecencyFillStrategy()
        self._matcher = matcher or TieredMatcher.default()

    def _logger_for(self, portal_id: str) -> Logger:
        if portal_id not in self._loggers:
            self._loggers[portal_id] = get_logger("deduplication", portal_id)
        return self._loggers[portal_id]

    def deduplicate_version(self, version_id: uuid.UUID) -> uuid.UUID | None:
        """Assign the version to a cluster and refresh the merged snapshot.

        Returns the cluster id when a snapshot was (re)merged — the caller
        should enqueue the downstream ``enhance_cluster`` task — or None on
        the skip paths.
        """
        outbox = self._lock_outbox(version_id)
        if outbox.status == DedupJobStatus.DONE:
            get_logger("deduplication").debug(
                "dedup skipped (already done)", version_id=str(version_id)
            )
            return None

        outbox.status = DedupJobStatus.IN_PROGRESS
        outbox.attempt_count += 1
        outbox.last_error = None
        self._s.flush()

        version = self._s.get(canonical.JobVersion, version_id)
        assert version is not None, f"missing JobVersion {version_id}"

        job = self._s.get(canonical.Job, version.job_id)
        assert job is not None
        portal = self._s.get(ing.IngestionPortal, job.portal_uid)
        portal_id = portal.portal_id if portal is not None else "general"

        if version.normalization_status != NormalizationStatus.COMPLETED:
            self._logger_for(portal_id).debug(
                "dedup skipped (normalization not completed)",
                version_id=str(version_id),
                normalization_status=getattr(
                    version.normalization_status,
                    "value",
                    version.normalization_status,
                ),
            )
            self._finish_outbox(outbox)
            return None

        if job.cluster_id is None:
            cluster_obj, reason = self._matcher.find_or_create(
                version=version,
                session=self._s,
                portal_id=portal_id,
            )
            job.cluster_id = cluster_obj.id
            job.cluster_match_reason = reason
            self._s.flush()
            if reason == MatchReason.SINGLETON:
                self._logger_for(portal_id).info(
                    "new cluster created",
                    version_id=str(version_id),
                    cluster_id=str(cluster_obj.id),
                    reason=reason.value,
                )
            else:
                self._logger_for(portal_id).info(
                    "job assigned to existing cluster",
                    version_id=str(version_id),
                    cluster_id=str(cluster_obj.id),
                    reason=reason.value,
                )
        else:
            fetched = self._s.get(cluster_models.JobCluster, job.cluster_id)
            assert fetched is not None
            cluster_obj = fetched

        self._refresh_snapshot(cluster_obj, portal_id)
        self._finish_outbox(outbox)
        self._handoff_to_enhancement(cluster_obj.id)
        return cluster_obj.id

    def _handoff_to_enhancement(self, cluster_id: uuid.UUID) -> None:
        """Create or reset the EnhancerJob(QUEUED) outbox for this cluster.

        Every snapshot (re)merge re-queues enhancement: the pipeline skips
        the LLM call when no whitelisted field is empty, so re-runs after a
        new member arrives are cheap.
        """
        outbox = self._s.execute(
            select(enhancement_models.EnhancerJob).where(
                enhancement_models.EnhancerJob.cluster_id == cluster_id
            )
        ).scalar_one_or_none()
        if outbox is None:
            self._s.add(
                enhancement_models.EnhancerJob(
                    cluster_id=cluster_id,
                    status=enhancement_models.EnhancerJobStatus.QUEUED,
                    enqueued_at=_utcnow(),
                )
            )
        else:
            outbox.status = enhancement_models.EnhancerJobStatus.QUEUED
            outbox.last_error = None
            outbox.completed_at = None
        self._s.flush()

    def _lock_outbox(self, version_id: uuid.UUID) -> cluster_models.DedupJob:
        row = self._s.execute(
            select(cluster_models.DedupJob)
            .where(cluster_models.DedupJob.job_version_id == version_id)
            .with_for_update()
        ).scalar_one()
        return row

    def _finish_outbox(self, outbox: cluster_models.DedupJob) -> None:
        outbox.status = DedupJobStatus.DONE
        outbox.processed_at = _utcnow()
        self._s.flush()

    def _refresh_snapshot(self, cluster_obj: cluster_models.JobCluster, portal_id: str) -> None:
        members = self._load_members(cluster_obj.id)
        merged = self._merge.merge(members, match_reason=cluster_obj.match_reason)

        for attr in (
            "title",
            "description_markdown",
            "description_plain",
            "posted_at",
            "valid_through",
            "language_of_listing",
            "employment_type",
            "contract_term",
            "seniority",
            "category",
            "job_team",
            "job_department",
            "remote_policy",
            "work_from_anywhere",
            "wfa_days_per_year",
            "timezone_overlap_hours",
            "relocation_offered",
            "visa_sponsorship",
            "salary_min",
            "salary_max",
            "salary_currency",
            "salary_period",
            "salary_equity",
            "salary_commission",
            "experience_min_years",
            "experience_max_years",
            "education_min",
            "skills",
        ):
            setattr(cluster_obj, attr, getattr(merged.canonical, attr))

        cluster_obj.merge_strategy = self._merge.name
        cluster_obj.member_count = len(members)
        cluster_obj.merged_at = _utcnow()
        cluster_obj.updated_at = _utcnow()

        strict_values = {m.fingerprint_strict for m in members if m.fingerprint_strict}
        cluster_obj.fingerprint_strict = (
            next(iter(strict_values)) if len(strict_values) == 1 else None
        )
        most_recent = max(members, key=lambda m: (m.normalized_at, str(m.job_id)))
        if most_recent.fingerprint_loose:
            cluster_obj.fingerprint_loose = most_recent.fingerprint_loose

        # Wipe + rewrite child rows. Cheaper than diffing and FK'd to
        # the cluster, not to any one Job.
        for loc in list(cluster_obj.locations):
            self._s.delete(loc)
        for lang in list(cluster_obj.languages):
            self._s.delete(lang)
        self._s.flush()

        for loc in merged.locations:
            self._s.add(
                cluster_models.JobClusterLocation(
                    cluster_id=cluster_obj.id,
                    country_iso2=loc.country_iso2,
                    region=loc.region,
                    city=loc.city,
                    raw_text=loc.raw_text,
                    is_primary=loc.is_primary,
                )
            )
        for lang in merged.languages:
            self._s.add(
                cluster_models.JobClusterLanguage(
                    cluster_id=cluster_obj.id,
                    language_iso639_1=lang.language_iso639_1,
                    level=lang.level,
                    requirement=lang.requirement,
                    skills_breakdown=lang.skills_breakdown,
                    raw_text=lang.raw_text,
                )
            )
        self._s.flush()
        self._logger_for(portal_id).debug(
            "cluster snapshot refreshed", cluster_id=str(cluster_obj.id), member_count=len(members)
        )

    def _load_members(self, cluster_id: uuid.UUID) -> list[ClusterMember]:
        jobs = (
            self._s.execute(select(canonical.Job).where(canonical.Job.cluster_id == cluster_id))
            .scalars()
            .all()
        )
        if not jobs:
            return []

        job_ids = [j.id for j in jobs]
        versions = (
            self._s.execute(
                select(canonical.JobVersion)
                .where(
                    canonical.JobVersion.job_id.in_(job_ids),
                    canonical.JobVersion.is_current.is_(True),
                    canonical.JobVersion.normalization_status == NormalizationStatus.COMPLETED,
                )
                .options(
                    selectinload(canonical.JobVersion.locations),
                    selectinload(canonical.JobVersion.languages),
                )
            )
            .scalars()
            .all()
        )

        version_by_job = {v.job_id: v for v in versions}
        members: list[ClusterMember] = []
        for job in jobs:
            version = version_by_job.get(job.id)
            if version is None:
                continue
            members.append(
                ClusterMember(
                    job_id=job.id,
                    normalized_at=version.normalized_at,
                    view=self._version_to_view(version),
                    locations=[self._location_to_row(loc) for loc in version.locations],
                    languages=[self._language_to_row(lang) for lang in version.languages],
                    fingerprint_strict=version.fingerprint_hash,
                    fingerprint_loose=version.fingerprint_loose,
                )
            )
        return members

    @staticmethod
    def _version_to_view(v: canonical.JobVersion) -> ClusterCanonicalView:
        return ClusterCanonicalView(
            title=v.title,
            description_markdown=v.description_markdown,
            description_plain=v.description_plain,
            posted_at=v.posted_at,
            valid_through=v.valid_through,
            language_of_listing=v.language_of_listing,
            employment_type=v.employment_type,
            contract_term=v.contract_term,
            seniority=v.seniority,
            category=v.category,
            job_team=v.job_team,
            job_department=v.job_department,
            remote_policy=v.remote_policy,
            work_from_anywhere=v.work_from_anywhere,
            wfa_days_per_year=v.wfa_days_per_year,
            timezone_overlap_hours=v.timezone_overlap_hours,
            relocation_offered=v.relocation_offered,
            visa_sponsorship=v.visa_sponsorship,
            salary_min=v.salary_min,
            salary_max=v.salary_max,
            salary_currency=v.salary_currency,
            salary_period=v.salary_period,
            salary_equity=v.salary_equity,
            salary_commission=v.salary_commission,
            experience_min_years=v.experience_min_years,
            experience_max_years=v.experience_max_years,
            education_min=v.education_min,
            skills=list(v.skills) if v.skills else None,
        )

    @staticmethod
    def _location_to_row(loc: canonical.JobLocation) -> ClusterLocationRow:
        return ClusterLocationRow(
            country_iso2=loc.country_iso2,
            region=loc.region,
            city=loc.city,
            raw_text=loc.raw_text,
            is_primary=loc.is_primary,
        )

    @staticmethod
    def _language_to_row(lang: canonical.JobLanguage) -> ClusterLanguageRow:
        return ClusterLanguageRow(
            language_iso639_1=lang.language_iso639_1,
            level=lang.level,
            requirement=lang.requirement,
            skills_breakdown=lang.skills_breakdown,
            raw_text=lang.raw_text,
        )
