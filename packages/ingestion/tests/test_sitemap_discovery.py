from datetime import datetime, timezone

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.discovery.service import DiscoveryService
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse

_PORTAL_YAML = """
version: 1
portals:
  - id: sitemap-portal
    name: Sitemap portal
    base_url: https://example.com
    default_driver: html
    discovery:
      start_urls: ["/sitemap.xml"]
      listing_links:
        selector: "url > loc"
        href_source: text
        parser: xml
        external_id_pattern: "reference=(?P<id>\\\\d+)"
      max_listings: 2
    scraping:
      driver: html
      detail_url_template: "/job/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""


def _portal(tmp_path):
    path = tmp_path / "p.yml"
    path.write_text(_PORTAL_YAML, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _xml_response(url: str, body: str) -> HttpResponse:
    return HttpResponse(
        status_code=200,
        final_url=url,
        headers={"content-type": "application/xml"},
        content=body.encode("utf-8"),
    )


_SITEMAP_XML = """<?xml version="1.0" encoding="utf-8" standalone="yes"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://example.com/detail/?reference=1001</loc><lastmod>2026-05-15</lastmod></url>
  <url><loc>https://example.com/detail/?reference=1002</loc><lastmod>2026-05-15</lastmod></url>
  <url><loc>https://example.com/detail/?reference=1003</loc><lastmod>2026-05-14</lastmod></url>
</urlset>
"""


def test_sitemap_xml_discovery_extracts_listings(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://example.com/sitemap.xml",
        _xml_response("https://example.com/sitemap.xml", _SITEMAP_XML),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_incremental(portal)
    # max_listings = 2 caps an incremental run.
    assert [listing.external_id for listing in result.listings] == ["1001", "1002"]
    assert result.listings[0].listing_url == "https://example.com/detail/?reference=1001"


def test_max_listings_zero_means_no_cap(tmp_path) -> None:
    # Drop max_listings entirely and confirm we get all three.
    yaml_text = _PORTAL_YAML.replace("      max_listings: 2\n", "")
    path = tmp_path / "p.yml"
    path.write_text(yaml_text, encoding="utf-8")
    portal = load_portal_config(path, env={}).portals[0]
    http = FakeHttpClient()
    http.register(
        "https://example.com/sitemap.xml",
        _xml_response("https://example.com/sitemap.xml", _SITEMAP_XML),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_incremental(portal)
    assert [listing.external_id for listing in result.listings] == ["1001", "1002", "1003"]


def test_full_run_ignores_max_listings(tmp_path) -> None:
    """A full sweep must discover everything, regardless of max_listings."""
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://example.com/sitemap.xml",
        _xml_response("https://example.com/sitemap.xml", _SITEMAP_XML),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["1001", "1002", "1003"]
