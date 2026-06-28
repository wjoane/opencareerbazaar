"""DiscoveryRunService: the ingestion producer.

Paginates a portal, upserts source_listing_refs, and commits queued
scrape_jobs. For feed_split portals it splits the fetched feed into per-listing
spool parts and enqueues spool-backed jobs. It performs no detail scraping.
"""
from __future__ import annotations

import contextlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable
from urllib.parse import urljoin

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from jobfitengine_ingestion import (
    DiscoveredListing,
    HttpClient,
    PortalConfig,
    SpoolStore,
    materialize_ats_portal,
)
from jobfitengine_ingestion.http import HttpResponse
from jobfitengine_ingestion.crawler_policy import PolicyHttpClient
from jobfitengine_ingestion.discovery.service import DiscoveryService
from jobfitengine_ingestion.scrapers.parts import select_part

from jobfitengine_shared.logging import get_logger

from app.models import IngestionRun, ScrapeJob, SourceListingRef
from app.models.canonical import Company
from app.services.ingestion import persistence as P
from app.services.ingestion._error_utils import _sanitize_error

PolicyFactory = Callable[[PortalConfig, HttpClient], HttpClient]


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


@dataclass
class DiscoverySummary:
    run_id: uuid.UUID
    portal_id: str
    mode: str
    discovered: int
    enqueued: int


class DiscoveryRunService:
    def __init__(
        self, *, session_factory: sessionmaker[Session], http: HttpClient,
        spool: SpoolStore, clock: Callable[[], datetime] = _utcnow,
        policy_factory: PolicyFactory | None = None, max_attempts: int = 5,
    ) -> None:
        self._sf = session_factory
        self._http = http
        self._spool = spool
        self._clock = clock
        self._policy_factory = policy_factory or (lambda portal, h: PolicyHttpClient(h, portal))
        self._max_attempts = max_attempts

    def run_for_portal(self, portal: PortalConfig, *, mode: str) -> DiscoverySummary:
        now = self._clock()
        with self._sf() as session:
            portal_row = P.upsert_portal(session, portal, now=now)
            run = IngestionRun(portal_uid=portal_row.id, mode=mode, status="running",
                               started_at=now)
            session.add(run)
            session.commit()
            run_id, portal_uid = run.id, portal_row.id

        log = get_logger("ingestion", portal.id)
        log.info("discovery run started", portal_id=portal.id, mode=mode, run_id=str(run_id))

        try:
            if portal.ats is not None:
                discovered, enqueued = self._discover_ats(portal, portal_uid, run_id, mode)
            else:
                discovered, enqueued = self._discover_one(portal, portal_uid, run_id, mode)
            with self._sf() as session:
                run_row = session.get(IngestionRun, run_id)
                assert run_row is not None
                run_row.status = "completed"
                run_row.completed_at = self._clock()
                run_row.listings_discovered = discovered
                run_row.listings_enqueued = enqueued
                session.commit()
            log.info("discovery run completed", portal_id=portal.id, mode=mode, run_id=str(run_id),
                     discovered=discovered, enqueued=enqueued)
        except Exception as exc:  # noqa: BLE001 - boundary: record + reraise
            log.error("discovery run failed", portal_id=portal.id, mode=mode,
                      run_id=str(run_id), exc=exc)
            self._fail_run(run_id, str(exc))
            raise

        return DiscoverySummary(run_id=run_id, portal_id=portal.id, mode=mode,
                                discovered=discovered, enqueued=enqueued)

    def _discover_one(
        self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID, mode: str,
        id_namespace: str | None = None,
    ) -> tuple[int, int]:
        """Run discovery + enqueue for one concrete (non-template) portal.

        ``id_namespace`` (an ATS slug) prefixes the stored ref/spool identity so
        per-board-colliding ids stay unique under one portal; feed-part
        selection still uses the raw id.
        """
        http = self._policy_factory(portal, self._http)
        discovery = DiscoveryService(http, clock=self._clock)
        if mode == "full":
            disco = discovery.run_full(portal)
        else:
            seen = self._seen_external_ids(portal_uid)
            if id_namespace:
                prefix = f"{id_namespace}:"
                seen = {e[len(prefix):] for e in seen if e.startswith(prefix)}
            disco = discovery.run_incremental(portal, seen_external_ids=seen)
        enqueued = self._enqueue(portal, portal_uid, run_id, disco.listings,
                                 discovery.fetch_cache, id_namespace=id_namespace)
        return len(disco.listings), enqueued

    def _discover_ats(
        self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID, mode: str,
    ) -> tuple[int, int]:
        """Expand an ATS template portal across its registered companies.

        Each company's slug is substituted into a concrete PortalConfig and run
        through the standard discovery path, all under the one ATS IngestionPortal.
        """
        assert portal.ats is not None  # caller guards; satisfies the type checker
        log = get_logger("ingestion", portal.id)
        system = portal.ats.system
        namespaced = system in _NAMESPACED_ATS_SYSTEMS
        total_discovered = total_enqueued = 0
        for slug in self._ats_slugs(system):
            concrete = materialize_ats_portal(portal, slug)
            id_namespace = slug if namespaced else None
            discovered, enqueued = self._discover_one(
                concrete, portal_uid, run_id, mode, id_namespace=id_namespace)
            total_discovered += discovered
            total_enqueued += enqueued
            log.info("ats company discovered", portal_id=portal.id, ats_slug=slug,
                     discovered=discovered, enqueued=enqueued)
        return total_discovered, total_enqueued

    def _ats_slugs(self, system: str) -> list[str]:
        with self._sf() as session:
            return list(session.scalars(
                select(Company.ats_slug)
                .where(Company.ats_portal == system, Company.ats_slug.is_not(None))
                .distinct()
            ))

    def _enqueue(  # pylint: disable=too-many-locals
        self, portal: PortalConfig, portal_uid: uuid.UUID, run_id: uuid.UUID,
        listings: list[DiscoveredListing], feed_cache: dict[str, HttpResponse],
        id_namespace: str | None = None,
    ) -> int:
        """Insert one queued ScrapeJob per listing that has no open job.

        Spool parts are written *before* the corresponding job row is committed
        so a queued row always has a backing spool object. If the savepoint-based
        job insert loses the race (concurrent discovery), the pre-written part is
        deleted. If the outer commit fails, all parts written in this call are
        rolled back via best-effort deletes.
        """
        now = self._clock()
        enqueued = 0
        written_spool_keys: list[str] = []
        log = get_logger("ingestion", portal.id)
        with self._sf() as session:
            open_refs = self._listings_with_open_jobs(session, portal_uid)
            import sys as _sys
            print(f"DIAG enqueue: bind={session.get_bind().url!r} open_refs={open_refs} n_listings={len(listings)}", file=_sys.stderr)
            for listing in listings:
                ref = P.upsert_listing_ref(
                    session, portal_uid=portal_uid,
                    external_id=_namespaced(id_namespace, listing.external_id),
                    canonical_url=listing.canonical_url, listing_url=listing.listing_url, now=now,
                )
                session.flush()
                if ref.id in open_refs:
                    log.debug("job skipped (open job exists)", external_id=listing.external_id)
                    continue
                kind, input_ref, source_page_url, spool_bytes = self._job_input_plan(
                    portal, listing, run_id, feed_cache, id_namespace=id_namespace)
                if spool_bytes is not None:
                    self._spool.put_part(input_ref, spool_bytes, content_type="application/octet-stream")
                    written_spool_keys.append(input_ref)
                    log.debug("spool part written", key=input_ref)
                try:
                    sp = session.begin_nested()
                    session.add(ScrapeJob(
                        portal_uid=portal_uid, source_listing_ref_uid=ref.id, run_uid=run_id,
                        driver=portal.scraping.driver, status="queued", kind=kind,
                        input_ref=input_ref, source_page_url=source_page_url,
                        scheduled_at=now, available_at=now, max_attempts=self._max_attempts,
                    ))
                    session.flush()
                    sp.commit()
                except Exception as _diag_exc:  # noqa: BLE001 - unique index conflict from concurrent discovery
                    import sys as _sys, traceback as _tb
                    print(f"DIAG enqueue insert failed for {listing.external_id}: {_diag_exc!r}", file=_sys.stderr)
                    _tb.print_exc()
                    sp.rollback()
                    if spool_bytes is not None:
                        written_spool_keys.remove(input_ref)
                        with contextlib.suppress(Exception):
                            self._spool.delete_part(input_ref)
                    log.debug("job skipped (concurrent enqueue)", external_id=listing.external_id)
                    continue
                open_refs.add(ref.id)
                enqueued += 1
                print(f"DIAG enqueued listing {listing.external_id} ref={ref.id} kind={kind}", file=_sys.stderr)
            print(f"DIAG enqueue total before commit: {enqueued}", file=_sys.stderr)
            try:
                session.commit()
            except Exception:
                log.warn("spool cleanup on commit failure", keys_count=len(written_spool_keys))
                for key in written_spool_keys:
                    with contextlib.suppress(Exception):
                        self._spool.delete_part(key)
                raise
        return enqueued

    def _job_input_plan(
        self, portal: PortalConfig, listing: DiscoveredListing,
        run_id: uuid.UUID, feed_cache: dict[str, HttpResponse],
        id_namespace: str | None = None,
    ) -> tuple[str, str, str | None, bytes | None]:
        """Compute job kind, input_ref, source_page_url, and spool bytes (if any).

        Returns spool bytes in-memory rather than writing them so the caller
        can defer the write until after the job row is durably committed. The
        spool key is namespaced (so per-board-colliding ids don't share a key)
        while ``select_part`` uses the raw id to locate the posting in the feed.
        """
        if portal.scraping.input == "feed_split":
            feed_bytes = self._feed_bytes_for(listing, feed_cache)
            part = select_part(portal, feed_bytes, listing.external_id)
            key_id = _namespaced(id_namespace, listing.external_id)
            key = f"{portal.id}/{run_id}/{_safe(key_id)}.part"
            return "spool", key, listing.source_page_url, part
        return "remote", self._remote_url(portal, listing), None, None

    @staticmethod
    def _feed_bytes_for(listing: DiscoveredListing, feed_cache: dict[str, HttpResponse]) -> bytes:
        resp = feed_cache.get(listing.source_page_url) or next(iter(feed_cache.values()), None)
        if resp is None:
            raise RuntimeError(
                f"no cached feed for listing {listing.external_id!r} "
                f"(source_page_url={listing.source_page_url!r})"
            )
        return resp.content

    @staticmethod
    def _remote_url(portal: PortalConfig, listing: DiscoveredListing) -> str:
        tmpl = portal.scraping.detail_url_template
        if tmpl is None:
            return str(listing.listing_url)
        url = str(tmpl).format(external_id=listing.external_id)
        if url.startswith("http://") or url.startswith("https://"):
            return url
        return urljoin(str(portal.base_url) + "/", url.lstrip("/"))

    def _seen_external_ids(self, portal_uid: uuid.UUID) -> set[str]:
        with self._sf() as session:
            return set(session.scalars(
                select(SourceListingRef.external_id).where(SourceListingRef.portal_uid == portal_uid)
            ))

    @staticmethod
    def _listings_with_open_jobs(session: Session, portal_uid: uuid.UUID) -> set[uuid.UUID]:
        return set(session.scalars(
            select(ScrapeJob.source_listing_ref_uid).where(
                ScrapeJob.portal_uid == portal_uid,
                ScrapeJob.status.in_(("queued", "in_progress")),
            )
        ))

    def _fail_run(self, run_id: uuid.UUID, error: str) -> None:
        with self._sf() as session:
            run = session.get(IngestionRun, run_id)
            if run is not None:
                run.status = "failed"
                run.error = _sanitize_error(error)[:2000]
                run.completed_at = self._clock()
                session.commit()


def _safe(value: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in value) or "unknown"


# ATS systems whose per-board external ids are not globally unique and so must
# be slug-namespaced under one portal: Greenhouse numeric ids, Recruitee offer
# slugs, and Workable shortcodes are all per-board/per-account. Ashby/Lever ids
# and SmartRecruiters posting UUIDs are globally unique and need no namespacing.
_NAMESPACED_ATS_SYSTEMS = frozenset({"greenhouse", "recruitee", "workable"})


def _namespaced(id_namespace: str | None, external_id: str) -> str:
    """Prefix an external id with its ATS slug, when the system requires it."""
    return f"{id_namespace}:{external_id}" if id_namespace else external_id
