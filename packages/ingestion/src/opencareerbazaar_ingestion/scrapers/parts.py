"""feed_split seam: split a feed into per-listing parts (producer) and map a
single part into a RawScrapeResult (consumer).

Remote portals do not use this module — the consumer reuses the existing
driver.scrape() for them. Only feed_split drivers (json_api with detail_select,
rss_feed) are handled here.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Callable

from opencareerbazaar_ingestion.config import PortalConfig
from opencareerbazaar_ingestion.contracts import (
    HttpEnvelope,
    RawScrapeResult,
    ScrapeListingJob,
    SourceTrace,
)
from opencareerbazaar_ingestion.hashing import compute_content_hash
from opencareerbazaar_shared.mapping import apply_field_map, extract


class PartSelectionError(Exception):
    """Raised when a listing cannot be isolated from a feed payload."""


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


def select_part(portal: PortalConfig, feed_bytes: bytes, external_id: str) -> bytes:
    """Isolate one listing's raw payload from the fetched feed bytes."""
    driver = portal.scraping.driver
    if driver == "json_api":
        return _select_json(portal, feed_bytes, external_id)
    if driver == "rss_feed":
        return _select_rss(portal, feed_bytes, external_id)
    raise PartSelectionError(f"feed_split unsupported for driver {driver!r}")


def map_part(
    portal: PortalConfig,
    job: ScrapeListingJob,
    part_bytes: bytes,
    *,
    clock: Callable[[], datetime] = _now_utc,
    detail: Any = None,
) -> RawScrapeResult:
    """Map an already-isolated per-listing part into a RawScrapeResult.

    ``detail`` is the parsed ``enrich_url_template`` response, if configured.
    """
    driver = portal.scraping.driver
    if driver == "json_api":
        item = json.loads(part_bytes)
        if detail is not None:
            item = {**item, "detail": detail}
        raw, paths, partial = apply_field_map(item, portal.scraping.fields)
    elif driver == "rss_feed":
        from bs4 import BeautifulSoup, Tag

        from opencareerbazaar_ingestion.scrapers.html import _apply_html_field_map

        feed = portal.scraping.feed
        if feed is None:
            raise PartSelectionError("rss_feed driver requires a feed config")
        item = BeautifulSoup(part_bytes, "lxml-xml").find(feed.items_selector)
        if not isinstance(item, Tag):
            raise PartSelectionError(f"spool part for {job.external_id!r} has no feed item")
        raw, paths, partial = _apply_html_field_map(item, [], portal.scraping.fields)
    else:
        raise PartSelectionError(f"feed_split unsupported for driver {driver!r}")
    return _build_result(job, driver, raw, paths, partial, clock)


def _select_json(portal: PortalConfig, feed_bytes: bytes, external_id: str) -> bytes:
    select = portal.scraping.detail_select
    if select is None:
        raise PartSelectionError("json_api feed_split requires detail_select")
    items = extract(json.loads(feed_bytes), select.items_path)
    if isinstance(items, list):
        for item in items:
            candidate = extract(item, select.id_path)
            if candidate is not None and str(candidate) == external_id:
                return json.dumps(item).encode("utf-8")
    raise PartSelectionError(f"external_id {external_id!r} not found in feed")


def _select_rss(portal: PortalConfig, feed_bytes: bytes, external_id: str) -> bytes:
    from bs4 import BeautifulSoup

    from opencareerbazaar_ingestion.scrapers.rss_feed import find_feed_item

    soup = BeautifulSoup(feed_bytes, "lxml-xml")
    item = find_feed_item(soup, portal.scraping.feed, external_id)
    if item is None:
        raise PartSelectionError(f"external_id {external_id!r} not found in feed")
    return str(item).encode("utf-8")


def _build_result(
    job: ScrapeListingJob,
    driver: str,
    raw: dict[str, Any],
    paths: dict[str, str],
    partial: bool,
    clock: Callable[[], datetime],
) -> RawScrapeResult:
    return RawScrapeResult(
        portal_id=job.portal_id,
        listing_url=job.listing_url,
        canonical_url=job.canonical_url,
        external_id=job.external_id,
        driver=driver,
        fetched_at=clock(),
        http=HttpEnvelope(status_code=200, final_url=job.canonical_url),
        content_hash=compute_content_hash(raw),
        raw=raw,
        source_trace=SourceTrace(paths=paths, partial=partial),
    )
