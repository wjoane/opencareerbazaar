"""ScrapeWorkerService: the ingestion consumer.

Processes one leased scrape_jobs row: load bytes (fetch a remote URL or read a
spool part), map fields, write a raw snapshot only when content changes, enqueue
a normalizer job on content change, then mark the job completed / failed /
requeued-with-backoff.
"""

from __future__ import annotations

import json
import random
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable
from urllib.parse import urljoin

from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from opencareerbazaar_ingestion import (
    build_request_headers,
    default_registry,
    DriverRegistry,
    HttpClient,
    map_part,
    materialize_ats_portal,
    PartSelectionError,
    PolicyHttpClient,
    PortalConfig,
    RawArtifactStore,
    RawScrapeResult,
    ScrapeListingJob,
    SpoolPartNotFound,
    SpoolStore,
)

from opencareerbazaar_shared.logging import Logger, get_logger, portal_log_scope

from app.models import ScrapeJob, SourceListingRef
from app.services.ingestion import persistence as P
from app.services.ingestion._error_utils import _sanitize_error

PolicyFactory = Callable[[PortalConfig, HttpClient], HttpClient]

# Matches an HTTP status code in driver error strings without matching arbitrary
# numbers embedded in URL paths (e.g. "/jobs/4000" must not match "400").
# Pattern 1: "HTTP 403", "HTTP/1.1 404"
# Pattern 2: status code surrounded by quote/space/colon separators: "'403 Forbidden'"
_HTTP_STATUS_RE = re.compile(
    r"\bHTTP[/ ]?(\d{3})\b"
    r"|['\"\s:](\d{3})['\"\s]",
    re.IGNORECASE,
)
_PERMANENT_SPOOL_PATTERNS = frozenset({"no cached feed", "spool part not found"})


class PermanentScrapeError(RuntimeError):
    """Non-retryable scrape error: missing spool part, JSON decode failure, or config error."""


def _classify_error(error: str) -> tuple[bool, bool]:
    """Return ``(gone, permanent)`` for a scrape error string.

    ``gone`` — listing is permanently absent (404 / 410); mark the ref inactive.
    ``permanent`` — do not retry regardless of attempt count.
    """
    low = error.lower()
    if any(p in low for p in _PERMANENT_SPOOL_PATTERNS):
        return False, True
    m = _HTTP_STATUS_RE.search(error)
    if m:
        code = int(next(g for g in m.groups() if g is not None))
        gone = code in (404, 410)
        permanent = gone or (400 <= code < 500 and code != 429)
        return gone, permanent
    return False, False


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class ScrapeWorkerService:  # pylint: disable=too-many-instance-attributes
    def __init__(  # pylint: disable=too-many-arguments
        self,
        *,
        session_factory: sessionmaker[Session],
        http: HttpClient,
        store: RawArtifactStore,
        spool: SpoolStore,
        registry: DriverRegistry | None = None,
        clock: Callable[[], datetime] = _utcnow,
        policy_factory: PolicyFactory | None = None,
        worker_id: str = "worker",
        max_attempts: int = 5,
        backoff_base: int = 60,
        backoff_cap: int = 3600,
        lease_seconds: int = 600,
        enqueue_normalization: Callable[[str], object] | None = None,
    ) -> None:
        self._sf = session_factory
        self._enqueue_normalization = enqueue_normalization
        self._http = http
        self._store = store
        self._spool = spool
        self._registry = registry or default_registry()
        self._clock = clock
        self._policy_factory = policy_factory or (lambda portal, h: PolicyHttpClient(h, portal))
        self._worker_id = worker_id
        self._max_attempts = max_attempts
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        self._lease_seconds = lease_seconds
        self._loggers: dict[str, Logger] = {}

    def _logger_for(self, portal_id: str) -> Logger:
        if portal_id not in self._loggers:
            self._loggers[portal_id] = get_logger("ingestion", portal_id)
        return self._loggers[portal_id]

    def run_one(self, scrape_job_id: uuid.UUID, portal: PortalConfig) -> None:
        portal_id = portal.id
        now = self._clock()
        with self._sf() as session:
            # Atomically claim the job from the dispatcher. A duplicate Celery message
            # or a concurrent worker will find locked_by != 'dispatcher' and get
            # rowcount=0, preventing double-processing. The lease_expires_at guard
            # prevents a late message from processing a job whose dispatcher lease has
            # already expired (reclaim window before the next _reclaim_expired tick).
            claim = session.execute(
                update(ScrapeJob)
                .where(
                    ScrapeJob.id == scrape_job_id,
                    ScrapeJob.status == "in_progress",
                    ScrapeJob.locked_by == "dispatcher",
                    ScrapeJob.lease_expires_at >= now,
                )
                .values(
                    locked_by=self._worker_id,
                    lease_expires_at=now + timedelta(seconds=self._lease_seconds),
                )
                .execution_options(synchronize_session=False)
            )
            if claim.rowcount == 0:  # type: ignore[attr-defined]
                self._logger_for(portal_id).debug(
                    "claim skipped (already claimed or expired)", scrape_job_id=str(scrape_job_id)
                )
                return
            job = session.get(ScrapeJob, scrape_job_id)
            assert job is not None
            job.started_at = job.started_at or now
            job.attempts += 1
            attempts = job.attempts
            if job.ats_slug is not None:
                portal = materialize_ats_portal(portal, job.ats_slug)
            kind, input_ref, ref_id = job.kind, job.input_ref, job.source_listing_ref_uid
            listing = session.get(SourceListingRef, ref_id)
            assert listing is not None
            # For remote jobs, use the stored input_ref URL rather than re-deriving
            # from portal config, so queued jobs are not affected by config changes.
            listing_url = input_ref if kind == "remote" else listing.listing_url
            listing_external_id = listing.external_id
            sjob = ScrapeListingJob(
                portal_id=portal.id,
                listing_url=listing_url,
                canonical_url=listing.canonical_url,
                external_id=listing.external_id,
                source_page_url=job.source_page_url,
                driver=portal.scraping.driver,
                run_id=str(job.run_uid) if job.run_uid else "scrape",
            )
            session.commit()

        self._logger_for(portal_id).debug(
            "scrape started",
            scrape_job_id=str(scrape_job_id),
            kind=kind,
            portal_id=portal_id,
            external_id=listing_external_id,
            attempt=attempts,
        )

        try:
            with portal_log_scope(portal_id):
                scrape = self._produce(kind, input_ref, sjob, portal)
        except PermanentScrapeError as exc:
            self._finalize_failure(
                scrape_job_id, str(exc), attempts, portal_id=portal_id, force_permanent=True
            )
            return
        except Exception as exc:  # noqa: BLE001 - boundary: classify + record
            self._finalize_failure(scrape_job_id, str(exc), attempts, portal_id=portal_id)
            return
        self._finalize_success(scrape_job_id, ref_id, kind, input_ref, scrape, portal_id)

    def _produce(
        self, kind: str, input_ref: str, sjob: ScrapeListingJob, portal: PortalConfig
    ) -> RawScrapeResult:
        if kind == "spool":
            try:
                raw = self._spool.open_part(input_ref)
            except SpoolPartNotFound:
                raise PermanentScrapeError(f"spool part not found: {input_ref}")
            try:
                detail = self._fetch_detail(sjob, portal)
                return map_part(portal, sjob, raw, clock=self._clock, detail=detail)
            except (PartSelectionError, json.JSONDecodeError, ValueError, TypeError) as exc:
                raise PermanentScrapeError(f"mapping error: {exc}") from exc
        # When the portal uses detail_url_template, the json_api driver re-derives
        # the fetch URL from the current config, ignoring job.listing_url. Override
        # the template with the queued input_ref so the driver always fetches the URL
        # that was resolved at discovery time.  input_ref is an absolute URL with no
        # {external_id} placeholder, so the driver's .format() call is a no-op.
        fetch_portal = portal
        if portal.scraping.detail_url_template is not None:
            fetch_portal = portal.model_copy(
                update={
                    "scraping": portal.scraping.model_copy(
                        update={"detail_url_template": input_ref}
                    )
                }
            )
        policy_http = self._policy_factory(portal, self._http)
        try:
            driver_cls = self._registry.get(portal.scraping.driver)
        except KeyError as exc:
            raise PermanentScrapeError(f"unknown driver: {portal.scraping.driver!r}") from exc
        driver = driver_cls(policy_http, clock=self._clock)
        try:
            result = driver.scrape(sjob, fetch_portal)
        except json.JSONDecodeError as exc:
            raise PermanentScrapeError(f"json decode error: {exc}") from exc
        except (ValueError, TypeError) as exc:
            raise PermanentScrapeError(f"field mapping error: {exc}") from exc
        finally:
            driver.close()
        return result

    def _fetch_detail(self, sjob: ScrapeListingJob, portal: PortalConfig) -> Any:
        """Fetch the listing's enrichment document, or ``None`` when not configured."""
        template = portal.scraping.enrich_url_template
        if template is None:
            return None
        url = urljoin(portal.base_url + "/", template.format(external_id=sjob.external_id))
        response = self._policy_factory(portal, self._http).get(
            url, headers=build_request_headers(portal)
        )
        if response.status_code >= 400:
            raise RuntimeError(f"HTTP {response.status_code} from {url}")
        return response.json()

    def _finalize_success(
        self,
        job_id: uuid.UUID,
        ref_id: uuid.UUID,
        kind: str,
        input_ref: str,
        scrape: RawScrapeResult,
        portal_id: str,
    ) -> None:
        now = self._clock()
        normalizer_job_id: uuid.UUID | None = None
        with self._sf() as session:
            job = session.get(ScrapeJob, job_id)
            assert job is not None
            if job.locked_by != self._worker_id:
                self._logger_for(portal_id).debug(
                    "finalization skipped (lease reclaimed)", scrape_job_id=str(job_id)
                )
                return  # lease was reclaimed by dispatcher; skip stale finalization
            listing = session.get(SourceListingRef, ref_id)
            assert listing is not None
            if listing.latest_content_hash != scrape.content_hash:
                snapshot = self._store.put(scrape)
                snap_row = P.record_snapshot(
                    session,
                    portal_uid=job.portal_uid,
                    listing=listing,
                    run_id=job.run_uid,
                    scrape_job_id=job.id,
                    storage_key=snapshot.storage_key,
                    scrape=scrape,
                    now=now,
                )
                normalizer_job_id = P.link_latest_and_normalizer(
                    session,
                    listing,
                    portal_uid=job.portal_uid,
                    snapshot_uid=snap_row.id,
                    content_hash=scrape.content_hash,
                    now=now,
                )
                self._logger_for(portal_id).info(
                    "new snapshot stored",
                    scrape_job_id=str(job_id),
                    external_id=listing.external_id,
                    storage_key=snapshot.storage_key,
                )
            else:
                listing.last_checked_at = scrape.fetched_at
                self._logger_for(portal_id).debug(
                    "content unchanged, skipping snapshot",
                    scrape_job_id=str(job_id),
                    external_id=listing.external_id,
                )
            job.status = "completed"
            job.completed_at = now
            job.lease_expires_at = None
            session.commit()
        if normalizer_job_id is not None:
            self._publish_normalization(normalizer_job_id, portal_id)
        if kind == "spool":
            self._spool.delete_part(input_ref)

    def _publish_normalization(self, normalizer_job_id: uuid.UUID, portal_id: str) -> None:
        if self._enqueue_normalization is None:
            return
        try:
            self._enqueue_normalization(str(normalizer_job_id))
        except Exception as exc:  # noqa: BLE001 - the committed row is redriven later
            self._logger_for(portal_id).warn(
                "normalization enqueue failed; the queued NormalizerJob will be "
                "redriven by drain_stalled_outboxes",
                normalizer_job_id=str(normalizer_job_id),
                exc=exc,
            )

    def _finalize_failure(
        self,
        job_id: uuid.UUID,
        error: str,
        attempts: int,
        *,
        force_permanent: bool = False,
        portal_id: str = "general",
    ) -> None:
        now = self._clock()
        gone, permanent = _classify_error(error)
        if force_permanent:
            permanent = True
        with self._sf() as session:
            job = session.get(ScrapeJob, job_id)
            assert job is not None
            if job.locked_by != self._worker_id:
                self._logger_for(portal_id).debug(
                    "finalization skipped (lease reclaimed)", scrape_job_id=str(job_id)
                )
                return  # lease was reclaimed by dispatcher; skip stale finalization
            listing = session.get(SourceListingRef, job.source_listing_ref_uid)
            assert listing is not None
            listing.last_checked_at = now
            job.last_error = _sanitize_error(error)[:2000]
            job.lease_expires_at = None
            job.locked_by = None
            if not permanent and attempts < job.max_attempts:
                job.status = "queued"
                job.available_at = now + timedelta(seconds=self._backoff(attempts))
                self._logger_for(portal_id).warn(
                    "job requeued with backoff",
                    scrape_job_id=str(job_id),
                    external_id=listing.external_id,
                    attempt=attempts,
                    error=error[:200],
                )
            else:
                job.status = "failed"
                if gone and listing.status != "inactive":
                    listing.status = "inactive"
                    self._logger_for(portal_id).warn(
                        "listing marked inactive (gone)",
                        scrape_job_id=str(job_id),
                        external_id=listing.external_id,
                    )
                self._logger_for(portal_id).error(
                    "job permanently failed",
                    scrape_job_id=str(job_id),
                    external_id=listing.external_id,
                    attempt=attempts,
                    error=error[:200],
                )
            kind, input_ref, terminal = job.kind, job.input_ref, job.status == "failed"
            session.commit()
        if terminal and kind == "spool":
            self._spool.delete_part(input_ref)

    def _backoff(self, attempts: int) -> float:
        raw = min(self._backoff_base * (2 ** (attempts - 1)), self._backoff_cap)
        return random.uniform(0, raw)
