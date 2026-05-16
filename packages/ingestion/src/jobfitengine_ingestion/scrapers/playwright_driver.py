"""Playwright-backed scraper driver for JavaScript-rendered pages.

The driver opens a single Chromium context for the duration of a portal
run (significantly faster than launching the browser per page) and uses
the rendered HTML + ``HtmlScraperDriver`` extraction logic. That keeps
the JSON envelope shape identical across the HTML and Playwright
drivers.

Playwright is an optional dependency. Install the extra and the browser
binary before using this driver:

    pip install jobfitengine-ingestion[playwright]
    playwright install chromium

For deterministic tests, inject a custom ``PageFetcher`` — see
:class:`FakePageFetcher` in :mod:`jobfitengine_ingestion.scrapers.page_fetcher`.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Callable

from jobfitengine_ingestion.config import PortalConfig
from jobfitengine_ingestion.contracts import RawScrapeResult, ScrapeListingJob
from jobfitengine_ingestion.http import HttpClient, HttpResponse
from jobfitengine_ingestion.scrapers.base import BaseScraperDriver
from jobfitengine_ingestion.scrapers.html import _apply_html_field_map, _parse_jsonld_blocks
from jobfitengine_ingestion.scrapers.page_fetcher import PageFetcher, PlaywrightPageFetcher

logger = logging.getLogger(__name__)


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


class PlaywrightScraperDriver(BaseScraperDriver):
    """Scraper driver that renders pages with Playwright.

    Field extraction is identical to :class:`HtmlScraperDriver` — the
    same CSS, JSON-LD, and literal spec shapes apply.
    """

    name = "playwright"

    def __init__(
        self,
        http: HttpClient,
        *,
        clock: Callable[[], datetime] = _now_utc,
        fetch_cache: dict[str, HttpResponse] | None = None,
        fetcher: PageFetcher | None = None,
    ) -> None:
        super().__init__(http, clock=clock, fetch_cache=fetch_cache)
        self._fetcher = fetcher

    def _ensure_fetcher(self, portal: PortalConfig) -> PageFetcher:
        """Lazily build the Playwright fetcher with auth scoping and
        crawler-policy callbacks wired from the wrapped HTTP client.

        The same header builder as the httpx drivers populates
        ``extra_headers`` so ``portal.request.auth`` applies on the
        browser path.
        """

        if self._fetcher is None:
            self._fetcher = PlaywrightPageFetcher(
                user_agent=portal.request.user_agent,
                extra_headers=self._headers(portal),
                navigation_timeout_ms=portal.scraping.navigation_timeout_ms,
                auth_origin=portal.base_url,
                enforce_url=getattr(self._http, "enforce", None),
                is_allowed=getattr(self._http, "is_allowed", None),
            )
        return self._fetcher

    def close(self) -> None:
        if self._fetcher is not None:
            self._fetcher.close()
            self._fetcher = None

    def scrape(self, job: ScrapeListingJob, portal: PortalConfig) -> RawScrapeResult:
        fetcher = self._ensure_fetcher(portal)
        delay_ms = portal.scraping.inter_request_delay_ms
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)

        response = fetcher.fetch(
            job.listing_url,
            wait_for_selector=portal.scraping.wait_for_selector,
            wait_until=portal.scraping.wait_until,
        )
        if response.status_code >= 400:
            raise RuntimeError(
                f"scrape failed for {job.portal_id}/{job.external_id}: HTTP {response.status_code}"
            )

        from bs4 import BeautifulSoup

        soup = BeautifulSoup(response.text, "lxml")
        ld_blobs = _parse_jsonld_blocks(soup)
        raw, paths, partial = _apply_html_field_map(soup, ld_blobs, portal.scraping.fields)
        return self._build_result(
            job=job, response=response, raw=raw, paths=paths, partial=partial
        )
