"""Tests for the rss_items discovery mode and the rss_feed scraper driver."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.contracts import ScrapeListingJob
from opencareerbazaar_ingestion.discovery.service import DiscoveryService
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse
from opencareerbazaar_ingestion.pipeline import IngestionPipeline
from opencareerbazaar_ingestion.scrapers.rss_feed import RssFeedScraperDriver
from opencareerbazaar_ingestion.storage.filesystem import FilesystemArtifactStore


_FEED_BODY = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">
  <channel>
    <title>Demo Feed</title>
    <link>https://feed.example.com/rss</link>
    <description>demo</description>

    <item>
      <title>Senior Backend Engineer</title>
      <link>https://feed.example.com/jobs/senior-backend-1001</link>
      <guid>https://feed.example.com/jobs/senior-backend-1001</guid>
      <description><![CDATA[<p>Build distributed systems.</p>]]></description>
      <pubDate>Fri, 15 May 2026 07:00:00 +0000</pubDate>
      <category>Engineering</category>
      <dc:creator>Acme</dc:creator>
    </item>

    <item>
      <title>Product Designer</title>
      <link>https://feed.example.com/jobs/product-designer-2002</link>
      <guid>https://feed.example.com/jobs/product-designer-2002</guid>
      <description><![CDATA[<p>Design product surfaces.</p>]]></description>
      <pubDate>Thu, 14 May 2026 12:30:00 +0000</pubDate>
      <category>Design</category>
      <dc:creator>Acme</dc:creator>
    </item>

    <item>
      <title>Skipped (no trailing id)</title>
      <link>https://feed.example.com/jobs/no-id</link>
      <guid>x</guid>
      <pubDate>Wed, 13 May 2026 00:00:00 +0000</pubDate>
    </item>
  </channel>
</rss>
"""


_PORTAL_YAML = """
version: 1
portals:
  - id: rss-demo
    name: RSS demo
    base_url: https://feed.example.com
    default_driver: rss_feed
    discovery:
      start_urls: ["/rss"]
      rss_items:
        items_selector: "item"
        link_selector: "link"
        link_value: text
        external_id_selector: "link"
        external_id_pattern: "-(?P<id>\\\\d+)$"
        posted_at_selector: "pubDate"
    scraping:
      driver: rss_feed
      detail_url_template: "/rss"
      feed:
        items_selector: "item"
        id_selector: "link"
        id_value: text
        id_pattern: "-(?P<id>\\\\d+)$"
      fields:
        title:
          selector: "title"
          value: text
        description_html:
          selector: "description"
          value: text
        posted_at:
          selector: "pubDate"
          value: text
        category:
          selector: "category"
          value: text
        creator:
          selector: "creator"
          value: text
        link:
          selector: "link"
          value: text
        source:
          literal: "feed.example.com"
"""


def _portal(tmp_path, yaml_text: str = _PORTAL_YAML):
    path = tmp_path / "p.yml"
    path.write_text(yaml_text, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _http():
    http = FakeHttpClient()
    http.register(
        "https://feed.example.com/rss",
        HttpResponse(
            status_code=200,
            final_url="https://feed.example.com/rss",
            headers={"content-type": "application/rss+xml"},
            content=_FEED_BODY.encode("utf-8"),
        ),
    )
    return http


# ----------------------------- discovery ---------------------------------


def test_rss_discovery_extracts_items_with_pattern(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = _http()
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    run = service.run_full(portal)
    # The third item has no trailing-digit id; the regex fails and the
    # fallback (last path segment "no-id") is used instead.
    ids = [listing.external_id for listing in run.listings]
    assert ids == ["1001", "2002", "no-id"]
    # posted_at is parsed from RFC-2822 pubDate.
    assert run.listings[0].posted_at == datetime(2026, 5, 15, 7, 0, tzinfo=timezone.utc)


def test_rss_discovery_link_attribute_mode(tmp_path) -> None:
    """Atom-style feeds put the URL in href=, not the text node."""

    atom_body = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <item>
      <title>Atom-shaped</title>
      <link href="https://feed.example.com/jobs/atom-9000" />
      <guid>9000</guid>
    </item>
  </channel>
</rss>
"""
    yaml_text = _PORTAL_YAML.replace(
        '        link_value: text\n        external_id_selector: "link"\n        external_id_pattern: "-(?P<id>\\\\d+)$"\n        posted_at_selector: "pubDate"',
        '        link_value: "attr:href"\n        external_id_selector: "guid"\n        external_id_value: text',
    )
    portal = _portal(tmp_path, yaml_text)
    http = FakeHttpClient()
    http.register(
        "https://feed.example.com/rss",
        HttpResponse(
            status_code=200,
            final_url="https://feed.example.com/rss",
            headers={"content-type": "application/rss+xml"},
            content=atom_body.encode("utf-8"),
        ),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    run = service.run_full(portal)
    assert [listing.external_id for listing in run.listings] == ["9000"]
    assert run.listings[0].canonical_url == "https://feed.example.com/jobs/atom-9000"


# ----------------------------- scraper -----------------------------------


def _job(external_id: str = "1001") -> ScrapeListingJob:
    return ScrapeListingJob(
        portal_id="rss-demo",
        listing_url=f"https://feed.example.com/jobs/x-{external_id}",
        canonical_url=f"https://feed.example.com/jobs/x-{external_id}",
        external_id=external_id,
        driver="rss_feed",
        run_id="r",
    )


def test_rss_scraper_extracts_fields(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = _http()
    driver = RssFeedScraperDriver(http, clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc))
    result = driver.scrape(_job("1001"), portal)
    assert result.raw["title"] == "Senior Backend Engineer"
    assert "Build distributed systems" in result.raw["description_html"]
    assert result.raw["category"] == "Engineering"
    # dc:creator -> bs4 strips the namespace when querying with `creator`.
    assert result.raw["creator"] == "Acme"
    assert result.raw["source"] == "feed.example.com"
    assert result.raw["link"] == "https://feed.example.com/jobs/senior-backend-1001"
    assert result.driver == "rss_feed"
    assert result.content_hash.startswith("sha256:")


def test_rss_scraper_reuses_cached_feed(tmp_path, passthrough_policy) -> None:
    portal = _portal(tmp_path)
    http = _http()
    pipeline = IngestionPipeline(
        http=http,
        store=FilesystemArtifactStore(tmp_path / "raw", snapshot_id_factory=lambda: "snap"),
        clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc),
        policy_factory=passthrough_policy,
    )
    result = pipeline.run_full(portal)
    assert result.discovered == 3
    # The first two items match the scraper's id_pattern; the third
    # falls back to its URL slug in discovery, which the scraper
    # cannot match -> a recorded failure (loud rather than silent).
    assert result.scraped == 2
    assert len(result.failures) == 1
    assert result.failures[0].listing.external_id == "no-id"
    # Feed fetched only once for the entire run.
    assert len(http.calls) == 1


def test_rss_scraper_raises_when_id_not_in_feed(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = _http()
    driver = RssFeedScraperDriver(http, clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc))
    with pytest.raises(RuntimeError, match="could not find"):
        driver.scrape(_job("does-not-exist"), portal)


def test_link_template_builds_the_page_url_for_feeds_with_only_an_id(tmp_path) -> None:
    yaml_text = (
        _PORTAL_YAML.replace(
            'link_selector: "link"',
            'link_selector: "guid"\n        link_template: "/job/{link}"',
            1,
        )
        .replace('external_id_selector: "link"', 'external_id_selector: "guid"')
        .replace('external_id_pattern: "-(?P<id>\\\\\\\\d+)$"\n', "")
    )
    assert "link_template" in yaml_text
    config = tmp_path / "p.yml"
    config.write_text(yaml_text, encoding="utf-8")
    portal = load_portal_config(config, env={}).portals[0]
    url = "https://feed.example.com/rss"
    body = "<rss><channel><item><title>A</title><guid>77</guid></item></channel></rss>"
    http = FakeHttpClient()
    http.register(url, HttpResponse(200, url, {}, body.encode()))
    [listing] = DiscoveryService(http).run_full(portal).listings
    assert listing.listing_url == "https://feed.example.com/job/77"
