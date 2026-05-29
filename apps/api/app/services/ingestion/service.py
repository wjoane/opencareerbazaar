"""IngestionService: persistence layer wrapping ``IngestionPipeline``.

The reusable package ``packages/ingestion`` knows nothing about
SQLAlchemy. This service runs the package-level pipeline and writes
its results (or per-listing failures) into the Postgres state tables
introduced in iteration 9.

Public methods are the Celery tasks' targets:

* :meth:`run_full_for_portal` / :meth:`run_incremental_for_portal`
  run a complete discovery + scrape pass and persist the outcome.
* :meth:`rescrape_listing` re-fetches a known listing, compares the
  content hash, and enqueues a normalizer job only when the hash
  changes — the "version detection" flow documented in the README.

The service is deliberately stateless: every public method opens its
own session via ``session_factory`` so callers can run tasks
concurrently from Celery workers without sharing transactions.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from jobfitengine_ingestion import (
    DriverRegistry,
    DiscoveredListing,
    HttpClient,
    IngestionPipeline,
    PipelineResult,
    PortalConfig,
    RawArtifactStore,
    RawScrapeResult,
    ScrapeListingJob,
    default_registry,
)
from jobfitengine_ingestion.crawler_policy import PolicyHttpClient

from app.models import (
    IngestionPortal,
    IngestionRun,
    NormalizerJob,
    RawListingSnapshot,
    SourceListingRef,
)

PolicyFactory = Callable[[PortalConfig, HttpClient], HttpClient]


def _default_policy_factory(portal: PortalConfig, http: HttpClient) -> HttpClient:
    return PolicyHttpClient(http, portal)

logger = logging.getLogger(__name__)


@dataclass
class RunSummary:
    """Lightweight result returned to Celery callers.

    Mirrors the shape Celery clients want without dragging ORM rows out
    of the session that produced them.
    """

    run_id: uuid.UUID
    portal_id: str
    mode: str
    status: str
    discovered: int
    scraped: int
    partial: int
    failed: int


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class IngestionService:
    """Persistence wrapper around :class:`IngestionPipeline`.

    ``policy_factory`` is the single source of truth for the per-portal
    crawler safety wrapper: the pipeline applies it to discovery +
    scrape fetches, :meth:`rescrape_listing` applies it to its one-off
    fetch, and tests can inject a passthrough.
    """

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        http: HttpClient,
        store: RawArtifactStore,
        registry: DriverRegistry | None = None,
        clock: Callable[[], datetime] = _utcnow,
        policy_factory: PolicyFactory | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._http = http
        self._store = store
        self._registry = registry or default_registry()
        self._clock = clock
        self._policy_factory = policy_factory or _default_policy_factory
        self._pipeline = IngestionPipeline(
            http=http,
            store=store,
            registry=self._registry,
            clock=clock,
            policy_factory=self._policy_factory,
        )

    # ------------------------------------------------------------------ runs

    def run_full_for_portal(self, portal: PortalConfig) -> RunSummary:
        """Run a full discovery + scrape pass and persist the outcome."""

        return self._run(portal, mode="full")

    def run_incremental_for_portal(self, portal: PortalConfig) -> RunSummary:
        """Run an incremental discovery + scrape pass."""

        return self._run(portal, mode="incremental")

    def _run(self, portal: PortalConfig, *, mode: str) -> RunSummary:
        """Persist a run row, execute the pipeline, then commit the outcome.

        The portal + run insert lives in its own short transaction so the
        long-running pipeline does not hold a DB connection. On a crash
        the run row already exists and is marked failed below.
        """

        with self._session_factory() as session:
            portal_row = self._upsert_portal(session, portal)
            run_row = IngestionRun(
                portal_uid=portal_row.id,
                mode=mode,
                status="running",
                started_at=self._clock(),
            )
            session.add(run_row)
            session.commit()
            run_id = run_row.id
            portal_uid = portal_row.id

        try:
            seen: set[str] | None = None
            if mode == "incremental":
                seen = self._load_seen_external_ids(portal_uid)
            seen_hashes = self._load_seen_content_hashes(portal_uid)
            if mode == "full":
                result = self._pipeline.run_full(
                    portal, seen_content_hashes=seen_hashes
                )
            else:
                result = self._pipeline.run_incremental(
                    portal,
                    seen_external_ids=seen,
                    seen_content_hashes=seen_hashes,
                )
        except Exception as exc:  # noqa: BLE001 - boundary; record + reraise
            self._fail_run(run_id, str(exc))
            raise

        return self._persist_run_results(run_id, portal_uid, mode, result)

    def _load_seen_external_ids(self, portal_uid: uuid.UUID) -> set[str]:
        with self._session_factory() as session:
            rows = session.execute(
                select(SourceListingRef.external_id).where(
                    SourceListingRef.portal_uid == portal_uid
                )
            ).scalars()
            return set(rows)

    def _load_seen_content_hashes(self, portal_uid: uuid.UUID) -> dict[str, str]:
        """Return ``{canonical_url: latest_content_hash}`` for known listings.

        Keyed by canonical URL because that is the documented dedup key for
        ``source_listing_refs`` and the field the pipeline's ``unchanged``
        check compares against.
        """

        with self._session_factory() as session:
            rows = session.execute(
                select(
                    SourceListingRef.canonical_url,
                    SourceListingRef.latest_content_hash,
                ).where(SourceListingRef.portal_uid == portal_uid)
            ).all()
            return {
                canonical_url: content_hash
                for canonical_url, content_hash in rows
                if content_hash is not None
            }

    def _persist_run_results(
        self,
        run_id: uuid.UUID,
        portal_uid: uuid.UUID,
        mode: str,
        result: PipelineResult,
    ) -> RunSummary:
        """Write snapshots, unchanged-touches, and failures to Postgres.

        Unchanged listings (matching content hash) only refresh
        ``last_checked_at`` — no snapshot row, no normalizer job —
        completing the dedup contract the pipeline started by skipping
        the artifact write.
        """

        with self._session_factory() as session:
            run = session.get(IngestionRun, run_id)
            assert run is not None

            for snapshot in result.snapshots:
                listing = self._upsert_listing_ref_from_result(
                    session, portal_uid, snapshot.result
                )
                snap_row = self._record_snapshot(
                    session,
                    portal_uid=portal_uid,
                    listing=listing,
                    run_id=run_id,
                    scrape_job_id=None,
                    storage_key=snapshot.storage_key,
                    scrape=snapshot.result,
                )
                self._link_latest_and_normalizer(session, listing, snap_row)

            for unchanged in result.unchanged:
                listing = self._upsert_listing_ref_from_result(
                    session, portal_uid, unchanged.result
                )
                listing.last_checked_at = unchanged.result.fetched_at

            for failure in result.failures:
                listing = self._upsert_listing_ref_from_discovered(
                    session, portal_uid, failure.listing
                )
                listing.last_checked_at = self._clock()

            run.status = "completed"
            run.completed_at = self._clock()
            run.listings_discovered = result.discovered
            run.listings_scraped = result.scraped
            run.listings_partial = result.partial
            run.listings_failed = len(result.failures)
            session.commit()

            portal_row = session.get(IngestionPortal, portal_uid)
            assert portal_row is not None
            return RunSummary(
                run_id=run.id,
                portal_id=portal_row.portal_id,
                mode=mode,
                status=run.status,
                discovered=run.listings_discovered,
                scraped=run.listings_scraped,
                partial=run.listings_partial,
                failed=run.listings_failed,
            )

    def _fail_run(self, run_id: uuid.UUID, error: str) -> None:
        with self._session_factory() as session:
            run = session.get(IngestionRun, run_id)
            if run is None:
                return
            run.status = "failed"
            run.error = error[:2000]
            run.completed_at = self._clock()
            session.commit()

    # -------------------------------------------------------------- rescrape

    def rescrape_listing(
        self, listing_ref_id: uuid.UUID, portal: PortalConfig
    ) -> RawListingSnapshot | None:
        """Re-fetch a known listing and update state on content change.

        Returns the new snapshot row when the content hash changed, or
        ``None`` when the listing was unchanged or the fetch failed.
        Same hash bumps ``last_checked_at`` only; a different hash
        stores the snapshot, updates the listing, and enqueues a
        normalizer job.

        The scrape itself runs outside any open session so the HTTP
        fetch never holds a DB connection, and reuses the pipeline's
        policy factory so rate-limit + robots semantics match full /
        incremental scans.
        """

        with self._session_factory() as session:
            listing = session.get(SourceListingRef, listing_ref_id)
            if listing is None:
                logger.warning(
                    "rescrape: listing_ref not found",
                    extra={"listing_ref_id": str(listing_ref_id)},
                )
                return None
            portal_uid = listing.portal_uid
            job = ScrapeListingJob(
                portal_id=portal.id,
                listing_url=listing.listing_url,
                canonical_url=listing.canonical_url,
                external_id=listing.external_id,
                driver=portal.scraping.driver,
                run_id="rescrape",
            )
            previous_hash = listing.latest_content_hash

        policy_http = self._policy_factory(portal, self._http)
        driver_cls = self._registry.get(portal.scraping.driver)
        driver = driver_cls(policy_http, clock=self._clock)
        try:
            scrape = driver.scrape(job, portal)
        except Exception as exc:  # noqa: BLE001 - boundary
            logger.warning(
                "rescrape: scrape failed",
                extra={
                    "portal_id": portal.id,
                    "listing_ref_id": str(listing_ref_id),
                    "error": str(exc),
                },
            )
            with self._session_factory() as session:
                listing = session.get(SourceListingRef, listing_ref_id)
                if listing is not None:
                    listing.last_checked_at = self._clock()
                    session.commit()
            return None
        finally:
            driver.close()

        if previous_hash == scrape.content_hash:
            with self._session_factory() as session:
                listing = session.get(SourceListingRef, listing_ref_id)
                if listing is not None:
                    listing.last_checked_at = self._clock()
                    session.commit()
            return None

        snapshot = self._store.put(scrape)
        with self._session_factory() as session:
            listing = session.get(SourceListingRef, listing_ref_id)
            assert listing is not None
            snap_row = self._record_snapshot(
                session,
                portal_uid=portal_uid,
                listing=listing,
                run_id=None,
                scrape_job_id=None,
                storage_key=snapshot.storage_key,
                scrape=scrape,
            )
            self._link_latest_and_normalizer(session, listing, snap_row)
            session.commit()
            session.refresh(snap_row)
            return snap_row

    # -------------------------------------------------------------- helpers

    def _upsert_portal(
        self, session: Session, portal: PortalConfig
    ) -> IngestionPortal:
        row = session.execute(
            select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
        ).scalar_one_or_none()
        if row is None:
            row = IngestionPortal(
                portal_id=portal.id,
                name=portal.name,
                enabled=portal.enabled,
                icon_filename=portal.icon,
                created_at=self._clock(),
                updated_at=self._clock(),
            )
            session.add(row)
            session.flush()
            return row
        if (
            row.name != portal.name
            or row.enabled != portal.enabled
            or row.icon_filename != portal.icon
        ):
            row.name = portal.name
            row.enabled = portal.enabled
            row.icon_filename = portal.icon
            row.updated_at = self._clock()
        return row

    def _upsert_listing_ref_from_result(
        self,
        session: Session,
        portal_uid: uuid.UUID,
        result: RawScrapeResult,
    ) -> SourceListingRef:
        return self._upsert_listing_ref(
            session,
            portal_uid=portal_uid,
            external_id=result.external_id,
            canonical_url=result.canonical_url,
            listing_url=result.listing_url,
        )

    def _upsert_listing_ref_from_discovered(
        self,
        session: Session,
        portal_uid: uuid.UUID,
        listing: DiscoveredListing,
    ) -> SourceListingRef:
        return self._upsert_listing_ref(
            session,
            portal_uid=portal_uid,
            external_id=listing.external_id,
            canonical_url=listing.canonical_url,
            listing_url=listing.listing_url,
        )

    def _upsert_listing_ref(
        self,
        session: Session,
        *,
        portal_uid: uuid.UUID,
        external_id: str,
        canonical_url: str,
        listing_url: str,
    ) -> SourceListingRef:
        row = session.execute(
            select(SourceListingRef).where(
                SourceListingRef.portal_uid == portal_uid,
                SourceListingRef.external_id == external_id,
            )
        ).scalar_one_or_none()
        now = self._clock()
        if row is None:
            row = SourceListingRef(
                portal_uid=portal_uid,
                external_id=external_id,
                canonical_url=canonical_url,
                listing_url=listing_url,
                status="active",
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(row)
            session.flush()
            return row
        row.last_seen_at = now
        if row.status == "possibly_inactive":
            row.status = "active"
        if row.canonical_url != canonical_url:
            row.canonical_url = canonical_url
        if row.listing_url != listing_url:
            row.listing_url = listing_url
        return row

    def _record_snapshot(
        self,
        session: Session,
        *,
        portal_uid: uuid.UUID,
        listing: SourceListingRef,
        run_id: uuid.UUID | None,
        scrape_job_id: uuid.UUID | None,
        storage_key: str,
        scrape: RawScrapeResult,
    ) -> RawListingSnapshot:
        snap = RawListingSnapshot(
            portal_uid=portal_uid,
            source_listing_ref_uid=listing.id,
            run_uid=run_id,
            scrape_job_uid=scrape_job_id,
            driver=scrape.driver,
            storage_key=storage_key,
            content_hash=scrape.content_hash,
            http_status=scrape.http.status_code,
            partial=scrape.source_trace.partial,
            fetched_at=scrape.fetched_at,
            created_at=self._clock(),
            source_trace=scrape.source_trace.model_dump(),
        )
        session.add(snap)
        session.flush()
        listing.last_scraped_at = scrape.fetched_at
        listing.last_checked_at = scrape.fetched_at
        return snap

    def _link_latest_and_normalizer(
        self,
        session: Session,
        listing: SourceListingRef,
        snapshot: RawListingSnapshot,
    ) -> None:
        """Update the listing's latest pointer and enqueue normalization
        when the content hash differs from what we last saw."""

        if listing.latest_content_hash == snapshot.content_hash:
            return
        listing.latest_content_hash = snapshot.content_hash
        listing.latest_snapshot_uid = snapshot.id
        session.add(
            NormalizerJob(
                portal_uid=snapshot.portal_uid,
                source_listing_ref_uid=listing.id,
                raw_snapshot_uid=snapshot.id,
                status="queued",
                created_at=self._clock(),
            )
        )

    # ------------------------------------------------------------ scheduling

    def find_due_portal_ids(
        self,
        portals: Iterable[PortalConfig],
        *,
        now: datetime | None = None,
    ) -> list[tuple[str, str]]:
        """Return `(portal_id, mode)` pairs that should run now.

        Rules:

        * an enabled portal with no recorded completed run yields
          ``(portal_id, "full")``;
        * after a successful full scan, the portal is eligible for an
          incremental scan once
          ``portal.discovery.incremental.interval_minutes`` have passed
          since the last completed incremental (or full) run;
        * disabled portals are skipped.

        Idempotent: callers may invoke per Celery beat tick without
        creating duplicate work — running runs are visible in
        ``ingestion_runs.status``.
        """

        now = now or self._clock()
        due: list[tuple[str, str]] = []
        with self._session_factory() as session:
            for portal in portals:
                if not portal.enabled:
                    continue
                portal_row = session.execute(
                    select(IngestionPortal).where(
                        IngestionPortal.portal_id == portal.id
                    )
                ).scalar_one_or_none()
                if portal_row is None:
                    due.append((portal.id, "full"))
                    continue
                running = session.execute(
                    select(IngestionRun).where(
                        IngestionRun.portal_uid == portal_row.id,
                        IngestionRun.status == "running",
                    )
                ).first()
                if running is not None:
                    continue
                last_full = session.execute(
                    select(IngestionRun)
                    .where(
                        IngestionRun.portal_uid == portal_row.id,
                        IngestionRun.mode == "full",
                        IngestionRun.status == "completed",
                    )
                    .order_by(IngestionRun.started_at.desc())
                ).first()
                if last_full is None:
                    due.append((portal.id, "full"))
                    continue
                incremental = portal.discovery.incremental
                if incremental is None or incremental.interval_minutes is None:
                    continue
                # ``scalar_one_or_none`` would raise once a portal has multiple
                # completed runs; ``.limit(1).scalars().first()`` tolerates any
                # row count.
                last_any = session.execute(
                    select(IngestionRun)
                    .where(
                        IngestionRun.portal_uid == portal_row.id,
                        IngestionRun.status == "completed",
                    )
                    .order_by(IngestionRun.started_at.desc())
                    .limit(1)
                ).scalars().first()
                if last_any is None:
                    due.append((portal.id, "incremental"))
                    continue
                # SQLite drops tzinfo on storage; coerce to UTC so the same
                # comparison works on both backends.
                started_at = last_any.started_at
                if started_at.tzinfo is None:
                    started_at = started_at.replace(tzinfo=timezone.utc)
                delta = now - started_at
                if delta.total_seconds() >= incremental.interval_minutes * 60:
                    due.append((portal.id, "incremental"))
        return due
