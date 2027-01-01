"""RSS-feed scraper driver.

Analogous to :class:`JsonApiScraperDriver` configured with
``detail_select``: one feed fetch returns every listing, and the driver
locates the matching ``<item>`` by ``external_id``. Per-listing fields
are extracted with the same CSS-selector + literal machinery used by
the HTML driver (no JSON-LD — RSS items rarely embed it).

Config shape:

.. code-block:: yaml

    scraping:
      driver: rss_feed
      detail_url_template: "/remote-jobs.rss"   # the feed URL
      feed:
        items_selector: "item"
        id_selector: "link"
        id_value: text                         # "text" | "attr:<name>"
        id_pattern: "/remote-jobs/(?P<id>[^/?#]+)"   # optional regex
      fields:
        title:       { selector: "title", value: text }
        description: { selector: "description", value: text }
        posted_at:   { selector: "pubDate", value: text }
        company:     { literal: "weworkremotely.com" }

The feed is fetched once and reused across all listings via the shared
per-pipeline ``fetch_cache``, so a portal with 100 listings still issues
exactly one HTTP request.
"""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urljoin

from opencareerbazaar_ingestion.config import PortalConfig
from opencareerbazaar_ingestion.contracts import RawScrapeResult, ScrapeListingJob
from opencareerbazaar_ingestion.dom_values import read_element_value
from opencareerbazaar_ingestion.scrapers.base import BaseScraperDriver
from opencareerbazaar_ingestion.scrapers.html import _apply_html_field_map


def find_feed_item(soup: Any, feed_cfg: Any, external_id: str) -> Any:
    """Return the <item> whose id matches external_id, or None."""
    pattern = re.compile(feed_cfg.id_pattern) if feed_cfg.id_pattern else None
    for item in soup.select(feed_cfg.items_selector):
        id_el = item.select_one(feed_cfg.id_selector)
        if id_el is None:
            continue
        raw_value = read_element_value(id_el, feed_cfg.id_value)
        if raw_value is None:
            continue
        candidate: str | None
        if pattern is not None:
            m = pattern.search(raw_value)
            if not m:
                continue
            groups = m.groupdict()
            candidate = groups.get("id") or (m.group(1) if m.groups() else None)
        else:
            candidate = raw_value.strip() or None
        if candidate == external_id:
            return item
    return None


class RssFeedScraperDriver(BaseScraperDriver):
    name = "rss_feed"

    def scrape(self, job: ScrapeListingJob, portal: PortalConfig) -> RawScrapeResult:
        scraping = portal.scraping
        if not scraping.detail_url_template:
            raise RuntimeError(
                f"rss_feed driver requires scraping.detail_url_template for {portal.id!r} "
                "(the feed URL)"
            )
        if scraping.feed is None:
            raise RuntimeError(
                f"rss_feed driver requires scraping.feed for {portal.id!r}"
            )

        feed_url = self._absolute(portal, scraping.detail_url_template)
        response = self._fetch(feed_url, portal)
        if response.status_code >= 400:
            raise RuntimeError(
                f"scrape failed for {job.portal_id}/{job.external_id}: HTTP {response.status_code}"
            )

        from bs4 import BeautifulSoup

        soup = BeautifulSoup(response.text, "lxml-xml")
        target = find_feed_item(soup, scraping.feed, job.external_id)

        if target is None:
            raise RuntimeError(
                f"rss_feed could not find item with external_id={job.external_id!r} "
                f"in feed {feed_url!r}"
            )

        raw, paths, partial = _apply_html_field_map(target, [], scraping.fields)
        return self._build_result(
            job=job, response=response, raw=raw, paths=paths, partial=partial
        )

    @staticmethod
    def _absolute(portal: PortalConfig, url: str) -> str:
        if url.startswith("http://") or url.startswith("https://"):
            return url
        return urljoin(portal.base_url + "/", url.lstrip("/"))


