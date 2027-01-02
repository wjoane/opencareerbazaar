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
from typing import Any, Callable
from urllib.parse import urljoin

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from opencareerbazaar_ingestion import (
    DiscoveredListing,
    DiscoveryFetchError,
    DiscoveryService,
    HttpClient,
    HttpResponse,
    PolicyHttpClient,
    PortalConfig,
    SpoolStore,
    materialize_ats_portal,
    select_part,
)

from opencareerbazaar_shared.logging import get_logger, portal_log_scope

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
        self,
        *,
        session_factory: sessionmaker[Session],
        http: HttpClient,
        spool: SpoolStore,
        clock: Callable[[], datetime] = _utcnow,
        policy_factory: PolicyFactory | None = None,
        max_attempts: int = 5,
    ) -> None:
        self._sf = session_factory
        self._http = http
        self._spool = spool
        self._clock = clock
        self._policy_factory = policy_factory or (lambda portal, h: PolicyHttpClient(h, portal))
        self._max_attempts = max_attempts

    def run_for_portal(self, portal: PortalConfig, *, mode: str) -> DiscoverySummary:
        """Discover one portal, resuming a run of the same mode that was cut off.

        A resumed run counts as started now, so the scheduler sees it as alive and
        does not find the portal due again right after it completes.
        """
        now = self._clock()
        with self._sf() as session:
            portal_row = P.upsert_portal(session, portal, now=now)
            dangling = session.execute(
                select(IngestionRun)
                .where(
                    IngestionRun.portal_uid == portal_row.id,
                    IngestionRun.mode == mode,
                    IngestionRun.status == "running",
                )
                .order_by(IngestionRun.started_at.desc())
                .limit(1)
            ).scalar_one_or_none()
            if dangling is not None:
                run_id, portal_uid = dangling.id, portal_row.id
                resume_state = dangling.resume_state
                dangling.started_at = now
                session.commit()
            else:
                run = IngestionRun(
                    portal_uid=portal_row.id, mode=mode, status="running", started_at=now
                )
                session.add(run)
                session.commit()
                run_id, portal_uid = run.id, portal_row.id
                resume_state = None

        log = get_logger("ingestion", portal.id)
        log.info("discovery run started", portal_id=portal.id, mode=mode, run_id=str(run_id))

        try:
            discover = self._discover_ats if portal.ats is not None else self._discover_one
            with portal_log_scope(portal.id):
                discover(portal, portal_uid, run_id, mode, resume_state=resume_state)
            with self._sf() as session:
                run_row = session.get(IngestionRun, run_id)
                assert run_row is not None
                run_row.status = "completed"
                run_row.completed_at = self._clock()
                run_row.resume_state = None
                discovered, enqueued = run_row.listings_discovered, run_row.listings_enqueued
                session.commit()
            log.info(
                "discovery run completed",
                portal_id=portal.id,
                mode=mode,
                run_id=str(run_id),
                discovered=discovered,
                enqueued=enqueued,
            )
        except Exception as exc:  # noqa: BLE001 - boundary: record + reraise
            log.error(
                "discovery run failed", portal_id=portal.id, mode=mode, run_id=str(run_id), exc=exc
            )
            self._fail_run(run_id, str(exc))
            raise

        return DiscoverySummary(
            run_id=run_id, portal_id=portal.id, mode=mode, discovered=discovered, enqueued=enqueued
        )

    def _discover_one(
        self,
        portal: PortalConfig,
        portal_uid: uuid.UUID,
        run_id: uuid.UUID,
        mode: str,
        id_namespace: str | None = None,
        resume_state: dict[str, Any] | None = None,
        *,
        ats_slug: str | None = None,
        ats_slug_index: int | None = None,
    ) -> tuple[int, int]:
        """Run discovery + enqueue for one concrete (non-template) portal.

        ``ats_slug`` names the company board being walked. It is stored on every
        job so later stages know which company the listing belongs to.

        ``id_namespace`` (an ATS slug) prefixes the stored ref/spool identity so
        per-board-colliding ids stay unique under one portal; feed-part
        selection still uses the raw id.

        Persistence happens per page via the ``on_page`` callback passed into
        ``DiscoveryService`` — ``_enqueue`` both writes the page's refs/jobs
        and advances the owning ``IngestionRun``'s counters and resume cursor
        in one commit. The totals returned here are only this call's own
        delta, used by ``_discover_ats`` for per-company logging; the durable
        totals live on the ``IngestionRun`` row.

        ``ats_slug_index``, when set, is merged into every page's persisted
        resume cursor so a kill mid-company preserves which company is in
        progress — without it, the first page committed after
        ``_advance_ats_slug_cursor`` runs would silently drop that value,
        since a page's own resume payload never carries it otherwise.

        The open-jobs set is loaded once here and mutated in place across
        every page's ``_enqueue`` call, rather than re-queried per page: with
        per-page persistence, a per-page query would re-scan every open job
        for the portal on every page of a run (quadratic over a long walk).
        """
        http = self._policy_factory(portal, self._http)
        discovery = DiscoveryService(http, clock=self._clock)
        totals = {"discovered": 0, "enqueued": 0}
        with self._sf() as session:
            open_refs = self._listings_with_open_jobs(session, portal_uid)

        def on_page(new_listings: list[DiscoveredListing], resume: dict[str, Any]) -> None:
            page = resume.pop("page", None)
            page_resume = (
                {**resume, "ats_slug_index": ats_slug_index}
                if ats_slug_index is not None
                else resume
            )
            enqueued = self._enqueue(
                portal,
                portal_uid,
                run_id,
                new_listings,
                discovery.fetch_cache,
                id_namespace=id_namespace,
                ats_slug=ats_slug,
                resume_state=page_resume,
                open_refs=open_refs,
                page=page,
            )
            totals["discovered"] += len(new_listings)
            totals["enqueued"] += enqueued

        if mode == "full":
            discovery.run_full(portal, on_page=on_page, resume_state=resume_state)
        else:
            seen = self._seen_external_ids(portal_uid)
            if id_namespace:
                prefix = f"{id_namespace}:"
                seen = {e[len(prefix) :] for e in seen if e.startswith(prefix)}
            discovery.run_incremental(
                portal, seen_external_ids=seen, on_page=on_page, resume_state=resume_state
            )
        return totals["discovered"], totals["enqueued"]

    def _discover_ats(
        self,
        portal: PortalConfig,
        portal_uid: uuid.UUID,
        run_id: uuid.UUID,
        mode: str,
        resume_state: dict[str, Any] | None = None,
    ) -> tuple[int, int]:
        """Expand an ATS template portal across its registered companies.

        Each company's slug is substituted into a concrete PortalConfig and run
        through the standard discovery path, all under the one ATS IngestionPortal.

        ``resume_state["ats_slug_index"]`` (when present) names the first
        not-yet-completed slug; earlier slugs are skipped entirely. The slug
        currently in progress also receives the rest of ``resume_state`` (its
        own HTTP/browser cursor) so a kill mid-page within one company resumes
        that company's own walk, not just the company boundary.

        A board that cannot be reached does not stop the other companies.
        """
        assert portal.ats is not None  # caller guards; satisfies the type checker
        log = get_logger("ingestion", portal.id)
        system = portal.ats.system
        total_discovered = total_enqueued = 0
        slugs = self._ats_slugs(system)
        resume_slug_index = resume_state.get("ats_slug_index", 0) if resume_state else 0
        for index, slug in enumerate(slugs):
            if index < resume_slug_index:
                continue
            concrete = materialize_ats_portal(portal, slug)
            try:
                discovered, enqueued = self._discover_one(
                    concrete,
                    portal_uid,
                    run_id,
                    mode,
                    id_namespace=slug if system in _NAMESPACED_ATS_SYSTEMS else None,
                    resume_state=resume_state if index == resume_slug_index else None,
                    ats_slug=slug,
                    ats_slug_index=index,
                )
            except DiscoveryFetchError as exc:
                log.warn("ats board unreachable", ats_slug=slug, exc=exc)
                discovered = enqueued = 0
            total_discovered += discovered
            total_enqueued += enqueued
            self._record_board_state(system, slug, mode=mode, has_listings=discovered > 0)
            log.info(
                "ats company discovered",
                portal_id=portal.id,
                ats_slug=slug,
                discovered=discovered,
                enqueued=enqueued,
            )
            self._advance_ats_slug_cursor(run_id, index + 1)
        return total_discovered, total_enqueued

    def _record_board_state(self, system: str, slug: str, *, mode: str, has_listings: bool) -> None:
        """Mark a board verified when it returned jobs, unverified when it is empty.

        An incremental run reports only new listings, so finding none says nothing
        about the board and leaves the mark unchanged.
        """
        if not has_listings and mode != "full":
            return
        with self._sf() as session:
            session.execute(
                update(Company)
                .where(Company.ats_portal == system, Company.ats_slug == slug)
                .values(ats_verified_at=self._clock() if has_listings else None)
            )
            session.commit()

    def _advance_ats_slug_cursor(self, run_id: uuid.UUID, next_slug_index: int) -> None:
        with self._sf() as session:
            run_row = session.get(IngestionRun, run_id)
            assert run_row is not None
            run_row.resume_state = {"ats_slug_index": next_slug_index}
            session.commit()

    def _ats_slugs(self, system: str) -> list[str]:
        with self._sf() as session:
            return list(
                session.scalars(
                    select(Company.ats_slug)
                    .where(Company.ats_portal == system, Company.ats_slug.is_not(None))
                    .distinct()
                    .order_by(Company.ats_slug)
                )
            )

    def _enqueue(  # pylint: disable=too-many-locals,too-many-arguments
        self,
        portal: PortalConfig,
        portal_uid: uuid.UUID,
        run_id: uuid.UUID,
        listings: list[DiscoveredListing],
        feed_cache: dict[str, HttpResponse],
        id_namespace: str | None = None,
        *,
        ats_slug: str | None = None,
        resume_state: dict[str, Any] | None = None,
        open_refs: set[uuid.UUID],
        page: dict[str, Any] | None = None,
    ) -> int:
        """Insert one queued ScrapeJob per listing that has no open job.

        Spool parts are written *before* the corresponding job row is committed
        so a queued row always has a backing spool object. If the savepoint-based
        job insert loses the race (concurrent discovery), the pre-written part is
        deleted. If the outer commit fails, all parts written in this call are
        rolled back via best-effort deletes.

        Also advances the owning ``IngestionRun``'s discovered/enqueued counters,
        per-page stats (``pages_crawled`` / ``page_stats``, from the ``page``
        descriptor stripped off the discovery payload), and ``resume_state`` in
        the same commit, so a kill right after this call returns leaves the run
        durably resumable from ``resume_state``.

        ``open_refs`` is owned by the caller (one query per ``_discover_one``
        call, not per page) and mutated in place as jobs are enqueued here, so
        later pages in the same walk see earlier pages' enqueues without a
        repeated query.
        """
        now = self._clock()
        enqueued = 0
        written_spool_keys: list[str] = []
        log = get_logger("ingestion", portal.id)
        with self._sf() as session:
            for listing in listings:
                ref = P.upsert_listing_ref(
                    session,
                    portal_uid=portal_uid,
                    external_id=_namespaced(id_namespace, listing.external_id),
                    canonical_url=listing.canonical_url,
                    listing_url=listing.listing_url,
                    now=now,
                )
                session.flush()
                if ref.id in open_refs:
                    log.debug("job skipped (open job exists)", external_id=listing.external_id)
                    continue
                kind, input_ref, source_page_url, spool_bytes = self._job_input_plan(
                    portal, listing, run_id, feed_cache, id_namespace=id_namespace
                )
                if spool_bytes is not None:
                    self._spool.put_part(
                        input_ref, spool_bytes, content_type="application/octet-stream"
                    )
                    written_spool_keys.append(input_ref)
                    log.debug("spool part written", key=input_ref)
                try:
                    sp = session.begin_nested()
                    session.add(
                        ScrapeJob(
                            portal_uid=portal_uid,
                            source_listing_ref_uid=ref.id,
                            run_uid=run_id,
                            driver=portal.scraping.driver,
                            status="queued",
                            kind=kind,
                            input_ref=input_ref,
                            source_page_url=source_page_url,
                            ats_slug=ats_slug,
                            scheduled_at=now,
                            available_at=now,
                            max_attempts=self._max_attempts,
                        )
                    )
                    session.flush()
                    sp.commit()
                except Exception as err:  # noqa: BLE001
                    sp.rollback()
                    if spool_bytes is not None:
                        written_spool_keys.remove(input_ref)
                        with contextlib.suppress(Exception):
                            self._spool.delete_part(input_ref)
                    if isinstance(err, IntegrityError):
                        log.debug(
                            "job skipped (concurrent enqueue)", external_id=listing.external_id
                        )
                    else:
                        log.warn("job enqueue failed", external_id=listing.external_id, exc=err)
                    continue
                open_refs.add(ref.id)
                enqueued += 1
            try:
                run_row = session.get(IngestionRun, run_id)
                assert run_row is not None
                run_row.listings_discovered += len(listings)
                run_row.listings_enqueued += enqueued
                if page is not None:
                    run_row.pages_crawled += 1
                    run_row.page_stats = [
                        *(run_row.page_stats or []),
                        {
                            "index": page.get("index"),
                            "url": page.get("url"),
                            "listings_new": len(listings),
                            "fetched_at": now.isoformat(),
                        },
                    ]
                run_row.resume_state = resume_state
                session.commit()
            except Exception:
                log.warn("spool cleanup on commit failure", keys_count=len(written_spool_keys))
                for key in written_spool_keys:
                    with contextlib.suppress(Exception):
                        self._spool.delete_part(key)
                raise
        return enqueued

    def _job_input_plan(
        self,
        portal: PortalConfig,
        listing: DiscoveredListing,
        run_id: uuid.UUID,
        feed_cache: dict[str, HttpResponse],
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
            return set(
                session.scalars(
                    select(SourceListingRef.external_id).where(
                        SourceListingRef.portal_uid == portal_uid
                    )
                )
            )

    @staticmethod
    def _listings_with_open_jobs(session: Session, portal_uid: uuid.UUID) -> set[uuid.UUID]:
        return set(
            session.scalars(
                select(ScrapeJob.source_listing_ref_uid).where(
                    ScrapeJob.portal_uid == portal_uid,
                    ScrapeJob.status.in_(("queued", "in_progress")),
                )
            )
        )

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
