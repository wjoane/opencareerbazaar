"""Base scraper driver: request shaping, retries, and envelope construction."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Callable

from opencareerbazaar_ingestion.config import PortalConfig
from opencareerbazaar_ingestion.contracts import (
    HttpEnvelope,
    RawScrapeResult,
    ScrapeListingJob,
    SourceTrace,
)
from opencareerbazaar_ingestion.hashing import compute_content_hash
from opencareerbazaar_ingestion.http import HttpClient, HttpResponse
from opencareerbazaar_ingestion.request_headers import build_request_headers


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


class BaseScraperDriver(ABC):
    """Common behaviour for scraper drivers."""

    #: Unique short name; registered in ``scrapers.registry.default_registry``.
    name: str = "base"

    def __init__(
        self,
        http: HttpClient,
        *,
        clock: Callable[[], datetime] = _now_utc,
        fetch_cache: dict[str, HttpResponse] | None = None,
    ) -> None:
        self._http = http
        self._clock = clock
        self.fetch_cache: dict[str, HttpResponse] = fetch_cache if fetch_cache is not None else {}

    def _headers(self, portal: PortalConfig) -> dict[str, str]:
        return build_request_headers(portal)

    def _fetch(self, url: str, portal: PortalConfig) -> HttpResponse:
        if url in self.fetch_cache:
            return self.fetch_cache[url]
        response = self._http.get(url, headers=self._headers(portal))
        self.fetch_cache[url] = response
        return response

    def _build_result(
        self,
        *,
        job: ScrapeListingJob,
        response: HttpResponse,
        raw: dict[str, object],
        paths: dict[str, str],
        partial: bool,
    ) -> RawScrapeResult:
        return RawScrapeResult(
            portal_id=job.portal_id,
            listing_url=job.listing_url,
            canonical_url=job.canonical_url,
            external_id=job.external_id,
            driver=self.name,
            fetched_at=self._clock(),
            http=HttpEnvelope(status_code=response.status_code, final_url=response.final_url),
            content_hash=compute_content_hash(raw),
            raw=raw,
            source_trace=SourceTrace(paths=paths, partial=partial),
        )

    @abstractmethod
    def scrape(self, job: ScrapeListingJob, portal: PortalConfig) -> RawScrapeResult:
        """Fetch + extract a single listing into a RawScrapeResult."""

    def close(self) -> None:
        """Release any per-run resources (e.g., a browser context).

        Default implementation is a no-op. The pipeline calls ``close()``
        after every portal run; drivers that hold long-lived resources
        must override this.
        """
