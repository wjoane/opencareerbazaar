# pylint: disable=duplicate-code  # YAML portal fixtures intentionally repeat across tests
from datetime import datetime, timezone

from bs4 import BeautifulSoup

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.contracts import ScrapeListingJob
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse
from opencareerbazaar_ingestion.scrapers.html import HtmlScraperDriver, _apply_html_field_map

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
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
        apply_url:
          selector: "a.apply"
          value: "attr:href"
        body_html:
          selector: "#description"
          value: html
        company:
          json_ld:
            type: JobPosting
            path: "hiringOrganization.name"
        full_schema:
          json_ld:
            type: JobPosting
            path: "$"
        source:
          literal: "html-board"
        missing:
          selector: ".does-not-exist"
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


_PAGE = """
<html>
<head>
  <script type="application/ld+json">
  {
    "@context": "https://schema.org/",
    "@type": "JobPosting",
    "title": "Backend Engineer",
    "hiringOrganization": {"@type": "Organization", "name": "Acme"},
    "datePosted": "2026-05-01T12:00:00Z"
  }
  </script>
</head>
<body>
  <h1>Backend Engineer</h1>
  <a class="apply" href="https://board.example.com/jobs/abc-001/apply">Apply</a>
  <div id="description"><p>We build <strong>things</strong>.</p></div>
</body>
</html>
"""


def test_html_scraper_extracts_css_ld_and_literal(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/jobs/abc-001",
        _html_response("https://board.example.com/jobs/abc-001", _PAGE),
    )
    driver = HtmlScraperDriver(http, clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc))
    job = ScrapeListingJob(
        portal_id="htmlboard",
        listing_url="https://board.example.com/jobs/abc-001",
        canonical_url="https://board.example.com/jobs/abc-001",
        external_id="abc-001",
        driver="html",
        run_id="r",
    )
    result = driver.scrape(job, portal)
    assert result.raw["title"] == "Backend Engineer"
    assert result.raw["apply_url"] == "https://board.example.com/jobs/abc-001/apply"
    assert "<strong>things</strong>" in result.raw["body_html"]
    assert result.raw["company"] == "Acme"
    assert result.raw["full_schema"]["@type"] == "JobPosting"
    assert result.raw["source"] == "html-board"
    assert result.raw["missing"] is None
    assert result.source_trace.partial is True  # because of "missing"
    assert result.content_hash.startswith("sha256:")


def test_html_scraper_rejects_path_string_specs(tmp_path) -> None:
    # Use a portal whose field map intentionally uses a path string (only
    # valid for the JSON driver) to make sure the HTML driver flags it.
    bad_yaml = _PORTAL_YAML.replace(
        '        title:\n          selector: "h1"\n          value: text',
        '        title: "h1"',
    )
    path = tmp_path / "p.yml"
    path.write_text(bad_yaml, encoding="utf-8")
    portal = load_portal_config(path, env={}).portals[0]
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/jobs/x",
        _html_response("https://board.example.com/jobs/x", _PAGE),
    )
    driver = HtmlScraperDriver(http, clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc))
    job = ScrapeListingJob(
        portal_id="htmlboard",
        listing_url="https://board.example.com/jobs/x",
        canonical_url="https://board.example.com/jobs/x",
        external_id="x",
        driver="html",
        run_id="r",
    )
    import pytest

    with pytest.raises(TypeError):
        driver.scrape(job, portal)


def test_join_combines_several_selectors_and_lists() -> None:
    soup = BeautifulSoup("<p>Oslo</p><p>Norway</p><i>1</i>", "lxml")
    raw, paths, partial = _apply_html_field_map(
        soup,
        [],
        {
            "place": {
                "join": [{"selector": "p", "multiple": True}, {"selector": "b"}, {"literal": "x"}],
                "separator": ", ",
            },
            "nothing": {"join": [{"selector": "b"}]},
        },
    )
    assert raw == {"place": "Oslo, Norway, x", "nothing": None}
    assert paths["place"] == "<join>"
    assert partial is True
