"""JSON-API scraper driver.

Two configurations are supported:

* ``detail_url_template`` - the driver issues a GET against the templated
  URL (``{external_id}`` is substituted) and runs the field map over the
  decoded JSON.
* ``detail_select`` - the driver looks up the listing inside a JSON
  payload already fetched into the shared cache (typically the board
  response from discovery), and runs the field map over the matched item.
"""

from __future__ import annotations

from typing import cast
from urllib.parse import urljoin

from jobfitengine_ingestion.config import DetailSelect, PortalConfig
from jobfitengine_ingestion.contracts import RawScrapeResult, ScrapeListingJob
from jobfitengine_ingestion.http import HttpResponse
from jobfitengine_ingestion.mapping import apply_field_map, extract
from jobfitengine_ingestion.scrapers.base import BaseScraperDriver


class JsonApiScraperDriver(BaseScraperDriver):
    name = "json_api"

    def scrape(self, job: ScrapeListingJob, portal: PortalConfig) -> RawScrapeResult:
        scraping = portal.scraping
        if scraping.detail_url_template is not None:
            url = self._absolute(portal, scraping.detail_url_template.format(external_id=job.external_id))
            response = self._fetch(url, portal)
            if response.status_code >= 400:
                raise RuntimeError(
                    f"scrape failed for {job.portal_id}/{job.external_id}: HTTP {response.status_code}"
                )
            payload = response.json()
            if scraping.detail_select is not None:
                payload = self._select_from(payload, scraping.detail_select, job.external_id)
        elif scraping.detail_select is not None:
            # No template; reuse the discovery board fetch from the cache.
            cached = self._cached_response_for_job(job)
            if cached is None:
                # Fall back to fetching the first discovery start_url.
                if portal.discovery.full is None:
                    raise RuntimeError(
                        f"portal {portal.id!r} requires a discovery.full start_url to reuse"
                    )
                url = self._absolute(portal, portal.discovery.full.start_urls[0])
                cached = self._fetch(url, portal)
            payload = self._select_from(cached.json(), scraping.detail_select, job.external_id)
            response = cached
        else:  # pragma: no cover - prevented by config validation
            raise RuntimeError("scraping config has neither detail_url_template nor detail_select")

        if payload is None:
            raise RuntimeError(
                f"detail_select could not find external_id={job.external_id!r} for {job.portal_id!r}"
            )

        raw, paths, partial = apply_field_map(payload, portal.scraping.fields)
        return self._build_result(
            job=job, response=response, raw=raw, paths=paths, partial=partial
        )

    @staticmethod
    def _absolute(portal: PortalConfig, url: str) -> str:
        if url.startswith("http://") or url.startswith("https://"):
            return url
        return urljoin(portal.base_url + "/", url.lstrip("/"))

    @staticmethod
    def _select_from(payload: object, select: DetailSelect, external_id: str) -> object | None:
        items = extract(payload, select.items_path)
        if not isinstance(items, list):
            return None
        for item in items:
            candidate = extract(item, select.id_path)
            if candidate is None:
                continue
            if str(candidate) == external_id:
                return cast(object, item)
        return None

    def _first_cached_response(self) -> HttpResponse | None:
        for response in self.fetch_cache.values():
            return response
        return None

    def _cached_response_for_job(self, job: ScrapeListingJob) -> HttpResponse | None:
        if job.source_page_url and job.source_page_url in self.fetch_cache:
            return self.fetch_cache[job.source_page_url]
        return self._first_cached_response()
