# pylint: disable=duplicate-code  # YAML portal fixtures intentionally repeat across tests
from datetime import datetime, timezone

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.discovery.service import DiscoveryService
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse

_PORTAL_YAML = """
version: 1
portals:
  - id: htmlboard
    name: HTML Board
    base_url: https://board.example.com
    default_driver: html
    discovery:
      start_urls: ["/jobs"]
      listing_links:
        selector: "a.job-card"
        href_attribute: "href"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""


def _portal(tmp_path):
    path = tmp_path / "p.yml"
    path.write_text(_PORTAL_YAML, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _html_response(url: str, body: str) -> HttpResponse:
    return HttpResponse(
        status_code=200,
        final_url=url,
        headers={"content-type": "text/html"},
        content=body.encode("utf-8"),
    )


def test_html_discovery_extracts_links(tmp_path) -> None:
    portal = _portal(tmp_path)
    body = """
    <html><body>
      <a class="job-card" href="/jobs/abc-001">Job A</a>
      <a class="job-card" href="https://board.example.com/jobs/def-002">Job B</a>
      <a class="other-link" href="/about">about</a>
    </body></html>
    """
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/jobs", _html_response("https://board.example.com/jobs", body)
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "run-1",
    )
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["abc-001", "def-002"]
    assert result.listings[0].canonical_url == "https://board.example.com/jobs/abc-001"


def test_html_discovery_deduplicates_by_external_id(tmp_path) -> None:
    portal = _portal(tmp_path)
    body = """
    <html><body>
      <a class="job-card" href="/jobs/abc-001">Card</a>
      <a class="job-card" href="/jobs/abc-001?utm_source=x">Same job again</a>
    </body></html>
    """
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/jobs", _html_response("https://board.example.com/jobs", body)
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["abc-001"]


def test_html_discovery_uses_last_path_segment_when_no_pattern(tmp_path) -> None:
    yaml_text = _PORTAL_YAML.replace(
        '\n        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"',
        "",
    )
    path = tmp_path / "p.yml"
    path.write_text(yaml_text, encoding="utf-8")
    portal = load_portal_config(path, env={}).portals[0]
    body = '<html><body><a class="job-card" href="/jobs/xyz-77/">x</a></body></html>'
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/jobs", _html_response("https://board.example.com/jobs", body)
    )
    service = DiscoveryService(
        http, clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc), run_id_factory=lambda: "r"
    )
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["xyz-77"]
