"""IngestionPipeline: discovery -> scrape -> raw artifact, in process.

The CLI demo and tests run this package surface directly. The API layer
wraps it in Celery tasks, Postgres state, and the configured artifact
store (filesystem for demos, S3/MinIO for the worker stack).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from opencareerbazaar_ingestion.config import PortalConfig
from opencareerbazaar_ingestion.contracts import (
    DiscoveredListing,
    RawScrapeResult,
    RawSnapshot,
    ScrapeListingJob,
)
from opencareerbazaar_ingestion.crawler_policy import PolicyHttpClient
from opencareerbazaar_ingestion.discovery.service import DiscoveryService
from opencareerbazaar_ingestion.http import HttpClient, HttpResponse
from opencareerbazaar_ingestion.scrapers.registry import DriverRegistry, default_registry
from opencareerbazaar_ingestion.storage.artifacts import RawArtifactStore
from opencareerbazaar_shared.logging import get_logger, portal_log_scope


PolicyFactory = Callable[[PortalConfig, HttpClient], HttpClient]


def _default_policy_factory(portal: PortalConfig, http: HttpClient) -> HttpClient:
    """Wrap ``http`` with the documented per-portal crawler safety policy."""

    return PolicyHttpClient(http, portal)


@dataclass
class PipelineFailure:
    listing: DiscoveredListing
    error: str


@dataclass
class PipelineUnchanged:
    """A scrape whose content hash matched the caller-supplied prior.

    Surfaced as a separate bucket from successful snapshots so the
    persistence layer can bump ``last_checked_at`` without writing a
    duplicate artifact or snapshot row.
    """

    listing: DiscoveredListing
    result: RawScrapeResult


@dataclass
class PipelineResult:
    portal_id: str
    run_id: str
    mode: str
    discovered: int
    scraped: int
    partial: int
    snapshots: list[RawSnapshot] = field(default_factory=list)
    unchanged: list[PipelineUnchanged] = field(default_factory=list)
    failures: list[PipelineFailure] = field(default_factory=list)


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


class IngestionPipeline:
    """Discovery + scrape + raw-artifact orchestration for one portal.

    ``policy_factory`` builds the per-portal :class:`HttpClient` wrapper
    that enforces rate-limit pacing and ``CRAWLER_RESPECT_ROBOTS_TXT``.
    Production code keeps the default :class:`PolicyHttpClient`; tests
    inject deterministic factories.
    """

    def __init__(
        self,
        *,
        http: HttpClient,
        store: RawArtifactStore,
        registry: DriverRegistry | None = None,
        clock: Callable[[], datetime] = _now_utc,
        policy_factory: PolicyFactory | None = None,
    ) -> None:
        self._http = http
        self._store = store
        self._registry = registry or default_registry()
        self._clock = clock
        self._policy_factory = policy_factory or _default_policy_factory

    def run_full(
        self,
        portal: PortalConfig,
        *,
        seen_content_hashes: dict[str, str] | None = None,
    ) -> PipelineResult:
        with portal_log_scope(portal.id):
            return self._run(
                portal, mode="full", seen_content_hashes=seen_content_hashes
            )

    def run_incremental(
        self,
        portal: PortalConfig,
        *,
        seen_external_ids: set[str] | None = None,
        seen_content_hashes: dict[str, str] | None = None,
    ) -> PipelineResult:
        with portal_log_scope(portal.id):
            return self._run(
                portal,
                mode="incremental",
                seen_external_ids=seen_external_ids,
                seen_content_hashes=seen_content_hashes,
            )

    def _run(
        self,
        portal: PortalConfig,
        *,
        mode: str,
        seen_external_ids: set[str] | None = None,
        seen_content_hashes: dict[str, str] | None = None,
    ) -> PipelineResult:
        """Run discovery + scrape for ``portal`` and return the result.

        Driver names are resolved before any network I/O so a typo in
        ``scraping.driver`` / ``default_driver`` fails fast instead of
        crawling the portal and erroring out at the first scrape. A
        single fetch cache is shared between discovery and the scraper
        so a board fetch can be reused when ``detail_select`` is set.
        """

        driver_cls = self._registry.get(portal.scraping.driver)
        self._registry.get(portal.default_driver)

        fetch_cache: dict[str, HttpResponse] = {}
        http = self._policy_factory(portal, self._http)
        discovery = DiscoveryService(http, clock=self._clock, fetch_cache=fetch_cache)
        if mode == "full":
            run = discovery.run_full(portal)
        else:
            run = discovery.run_incremental(portal, seen_external_ids=seen_external_ids)

        driver = driver_cls(http, clock=self._clock, fetch_cache=fetch_cache)

        result = PipelineResult(
            portal_id=portal.id, run_id=run.run_id, mode=mode, discovered=len(run.listings),
            scraped=0, partial=0,
        )
        get_logger("ingestion", portal.id).debug(
            "pipeline run started", portal_id=portal.id, mode=mode,
        )

        priors = seen_content_hashes or {}
        try:
            for listing in run.listings:
                job = ScrapeListingJob(
                    portal_id=portal.id,
                    listing_url=listing.listing_url,
                    canonical_url=listing.canonical_url,
                    external_id=listing.external_id,
                    source_page_url=listing.source_page_url,
                    driver=portal.scraping.driver,
                    run_id=run.run_id,
                )
                try:
                    scrape = driver.scrape(job, portal)
                except Exception as exc:  # noqa: BLE001 - boundary; log + continue
                    get_logger("ingestion", portal.id).warn(
                        "scrape failed",
                        exc=exc,
                        external_id=listing.external_id,
                        run_id=run.run_id,
                    )
                    result.failures.append(PipelineFailure(listing=listing, error=str(exc)))
                    continue
                prior_hash = priors.get(listing.canonical_url)
                if prior_hash is not None and prior_hash == scrape.content_hash:
                    result.unchanged.append(
                        PipelineUnchanged(listing=listing, result=scrape)
                    )
                    result.scraped += 1
                    if scrape.source_trace.partial:
                        result.partial += 1
                    continue
                snapshot = self._store.put(scrape)
                result.snapshots.append(snapshot)
                result.scraped += 1
                if scrape.source_trace.partial:
                    result.partial += 1
        finally:
            driver.close()
        get_logger("ingestion", portal.id).info(
            "pipeline run complete",
            portal_id=portal.id,
            mode=mode,
            discovered=result.discovered,
            scraped=result.scraped,
            unchanged=len(result.unchanged),
            failures=len(result.failures),
        )
        return result
