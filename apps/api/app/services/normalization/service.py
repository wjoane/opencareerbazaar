"""Persistence layer for normalized job versions.

Converts a :class:`NormalizedJobVersion` Pydantic document into the
canonical Postgres rows (``companies``, ``jobs``, ``job_versions``,
``job_locations``, ``job_languages``) using portable upsert idioms
(merge + check). The ``(job_id, content_hash)`` UNIQUE on
``job_versions`` is the idempotency boundary.

The service does **not** commit. The caller owns the transaction: it
either commits after a successful :meth:`persist` or rolls back on
error before recording the failure. Centralising the transaction
boundary in the worker lets the worker (a) record the failure cleanly
without the orphan-commit-after-failed-flush footgun, and (b) keep
persist + ``NormalizerJob`` lifecycle changes in a single atomic unit.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from opencareerbazaar_shared.logging import Logger, get_logger

from app.models import canonical, cluster as cluster_models, ingestion as ing
from app.services.normalization.company_resolver import CompanyResolver
from opencareerbazaar_deduplication import DedupJobStatus, company_domain
from opencareerbazaar_shared.text import normalize_company_name
from opencareerbazaar_normalization import (
    NormalizedJobVersion,
    NormalizedLanguage,
    NormalizedLocation,
)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class NormalizationService:
    """Stateless service. Flushes only — the caller commits or rolls back."""

    _loggers: dict[str, Logger] = {}

    def __init__(self, session: Session) -> None:
        self._s = session

    def _logger_for(self, portal_id: str) -> Logger:
        if portal_id not in self._loggers:
            self._loggers[portal_id] = get_logger("normalization", portal_id)
        return self._loggers[portal_id]

    def persist(
        self,
        *,
        nv: NormalizedJobVersion,
        normalizer_job_uid: uuid.UUID,
        raw_snapshot_uid: uuid.UUID,
        company: canonical.Company | None = None,
    ) -> canonical.JobVersion | None:
        """Upsert one normalized job version. Returns the new row or None if no-op.

        ``company`` is the known owner of the listing (the company registered for
        an ATS board). Without it the owner is resolved from the listing itself.

        Flushes pending changes but does not commit. The caller owns
        the transaction lifecycle.
        """

        company = self._upsert_company(nv, company)
        portal = self._s.execute(
            select(ing.IngestionPortal).where(ing.IngestionPortal.portal_id == nv.portal_id)
        ).scalar_one()
        listing = self._s.execute(
            select(ing.SourceListingRef).where(
                ing.SourceListingRef.portal_uid == portal.id,
                ing.SourceListingRef.external_id == nv.external_id,
            )
        ).scalar_one()
        job = self._upsert_job(
            nv,
            company_id=company.id,
            portal_uid=portal.id,
            source_listing_ref_uid=listing.id,
        )

        existing = self._s.execute(
            select(canonical.JobVersion).where(
                canonical.JobVersion.job_id == job.id,
                canonical.JobVersion.content_hash == nv.content_hash,
            )
        ).scalar_one_or_none()
        if existing is not None:
            dedup_job = self._s.execute(
                select(cluster_models.DedupJob).where(
                    cluster_models.DedupJob.job_version_id == existing.id
                )
            ).scalar_one_or_none()
            if dedup_job is not None and dedup_job.status == DedupJobStatus.FAILED:
                dedup_job.status = DedupJobStatus.PENDING
                dedup_job.last_error = None
                dedup_job.processed_at = None
                self._s.flush()
                self._logger_for(nv.portal_id).info(
                    "failed dedup job reset to pending",
                    portal_id=nv.portal_id,
                    external_id=nv.external_id,
                    version_id=str(existing.id),
                )
                return existing
            self._logger_for(nv.portal_id).debug(
                "normalization skipped (duplicate)",
                portal_id=nv.portal_id,
                external_id=nv.external_id,
                content_hash=nv.content_hash,
            )
            return None

        self._s.execute(
            update(canonical.JobVersion)
            .where(canonical.JobVersion.job_id == job.id, canonical.JobVersion.is_current.is_(True))
            .values(is_current=False)
        )

        version = canonical.JobVersion(
            job_id=job.id,
            raw_snapshot_uid=raw_snapshot_uid,
            normalizer_job_uid=normalizer_job_uid,
            content_hash=nv.content_hash,
            is_current=True,
            normalization_status=nv.normalization_status,
            normalized_at=nv.normalized_at,
            normalizer_version=nv.normalizer_version,
            title=nv.title,
            description_markdown=nv.description_markdown,
            description_plain=nv.description_plain,
            apply_url=nv.apply_url,
            posted_at=nv.posted_at,
            valid_through=nv.valid_through,
            source_url=nv.source_url,
            language_of_listing=nv.language_of_listing,
            employment_type=nv.employment_type,
            contract_term=nv.contract_term,
            seniority=nv.seniority,
            category=nv.category,
            job_team=nv.job_team,
            job_department=nv.job_department,
            remote_policy=nv.remote_policy,
            work_from_anywhere=nv.work_from_anywhere,
            wfa_days_per_year=nv.wfa_days_per_year,
            timezone_overlap_hours=nv.timezone_overlap_hours,
            relocation_offered=nv.relocation_offered,
            visa_sponsorship=nv.visa_sponsorship,
            salary_min=nv.salary_min,
            salary_max=nv.salary_max,
            salary_currency=nv.salary_currency,
            salary_period=nv.salary_period,
            salary_equity=nv.salary_equity,
            salary_commission=nv.salary_commission,
            salary_tiers_raw=nv.salary_tiers_raw,
            experience_min_years=nv.experience_min_years,
            experience_max_years=nv.experience_max_years,
            education_min=nv.education_min,
            skills_raw=nv.skills_raw,
            skills=nv.skills,
            extraction_metadata=nv.extraction_metadata,
            extraction_errors=[e.model_dump() for e in nv.extraction_errors],
            partial=nv.partial,
            fingerprint_hash=nv.fingerprint_hash,
            fingerprint_loose=nv.fingerprint_loose,
        )
        self._s.add(version)
        self._s.flush()

        self._s.add(
            cluster_models.DedupJob(
                job_version_id=version.id,
                status=DedupJobStatus.PENDING,
                enqueued_at=_utcnow(),
            )
        )

        for loc in nv.locations:
            self._s.add(self._location_row(version.id, loc))
        for lang in nv.languages:
            self._s.add(self._language_row(version.id, lang))

        self._s.flush()
        self._logger_for(nv.portal_id).info(
            "job version persisted",
            portal_id=nv.portal_id,
            external_id=nv.external_id,
            version_id=str(version.id),
            normalization_status=nv.normalization_status.value,
        )
        return version

    def _upsert_company(
        self, nv: NormalizedJobVersion, known: canonical.Company | None = None
    ) -> canonical.Company:
        company = known or CompanyResolver(self._s).resolve(
            name=nv.company.name,
            website_url=nv.company.website_url,
            hq_country=nv.company.hq_country_iso2,
        )
        incoming_key = normalize_company_name(nv.company.name)
        if normalize_company_name(company.display_name) == incoming_key:
            company.display_name = nv.company.name  # same identity: keep freshest form
        if nv.company.logo_url:
            company.logo_url = nv.company.logo_url
        if nv.company.website_url and not company.website_url:
            company.website_url = nv.company.website_url
        if company.domain is None and company.website_url:
            company.domain = company_domain(company.website_url)
        if company.hq_country_iso2 is None and nv.company.hq_country_iso2:
            company.hq_country_iso2 = nv.company.hq_country_iso2
        if company.company_size_bucket is None and nv.company.company_size_bucket:
            company.company_size_bucket = nv.company.company_size_bucket
        if company.company_type is None and nv.company.company_type:
            company.company_type = nv.company.company_type
        # Force a recency touch on every sighting: ``onupdate`` only fires when
        # some column actually changes, and a repeat listing may change none.
        company.updated_at = _utcnow()
        self._s.flush()
        return company

    def _upsert_job(
        self,
        nv: NormalizedJobVersion,
        *,
        company_id: uuid.UUID,
        portal_uid: uuid.UUID,
        source_listing_ref_uid: uuid.UUID,
    ) -> canonical.Job:
        existing = self._s.execute(
            select(canonical.Job).where(
                canonical.Job.portal_uid == portal_uid,
                canonical.Job.external_id == nv.external_id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.last_seen_at = _utcnow()
            existing.canonical_url = nv.canonical_url
            existing.updated_at = _utcnow()
            return existing
        row = canonical.Job(
            company_id=company_id,
            portal_uid=portal_uid,
            external_id=nv.external_id,
            canonical_url=nv.canonical_url,
            source_listing_ref_uid=source_listing_ref_uid,
            first_seen_at=_utcnow(),
            last_seen_at=_utcnow(),
        )
        self._s.add(row)
        self._s.flush()
        return row

    @staticmethod
    def _location_row(job_version_id: uuid.UUID, loc: NormalizedLocation) -> canonical.JobLocation:
        return canonical.JobLocation(
            job_version_id=job_version_id,
            country_iso2=loc.country_iso2,
            region=loc.region,
            city=loc.city,
            raw_text=loc.raw_text,
            is_primary=loc.is_primary,
        )

    @staticmethod
    def _language_row(job_version_id: uuid.UUID, lang: NormalizedLanguage) -> canonical.JobLanguage:
        return canonical.JobLanguage(
            job_version_id=job_version_id,
            language_iso639_1=lang.language_iso639_1,
            level=lang.level,
            requirement=lang.requirement,
            skills_breakdown=lang.skills_breakdown,
            raw_text=lang.raw_text,
        )
