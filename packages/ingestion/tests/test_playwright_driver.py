# pylint: disable=duplicate-code  # YAML portal fixtures intentionally repeat across tests
from dataclasses import dataclass, field
from datetime import datetime, timezone

import pytest

from jobfitengine_ingestion.config import load_portal_config
from jobfitengine_ingestion.contracts import ScrapeListingJob
from jobfitengine_ingestion.http import FakeHttpClient, HttpResponse
from jobfitengine_ingestion.scrapers.playwright_driver import PlaywrightScraperDriver


@dataclass
class FakePageFetcher:
    """In-memory PageFetcher used to validate driver behavior."""

    pages: dict[str, str] = field(default_factory=dict)
    calls: list[tuple[str, str | None, str]] = field(default_factory=list)
    close_calls: int = 0

    def fetch(self, url, *, wait_for_selector=None, wait_until="networkidle"):
        self.calls.append((url, wait_for_selector, wait_until))
        body = self.pages.get(url, "")
        return HttpResponse(
            status_code=200 if body else 404,
            final_url=url,
            headers={"content-type": "text/html"},
            content=body.encode("utf-8"),
        )

    def close(self):
        self.close_calls += 1


_PORTAL_YAML = """
version: 1
portals:
  - id: pw
    name: Playwright portal
    base_url: https://spa.example.com
    default_driver: playwright
    request:
      user_agent: "test-ua"
    discovery:
      full:
        start_urls: ["/jobs"]
        listing_links:
          selector: "a.card"
    scraping:
      driver: playwright
      detail_url_template: "/jobs/{external_id}"
      wait_for_selector: "h1.title"
      wait_until: networkidle
      fields:
        title:
          selector: "h1.title"
          value: text
        company:
          json_ld:
            type: JobPosting
            path: "hiringOrganization.name"
        source:
          literal: "pw"
"""

_RENDERED_PAGE = """
<html>
<head>
  <script type="application/ld+json">
  {"@context":"https://schema.org/","@type":"JobPosting","title":"X","hiringOrganization":{"@type":"Organization","name":"Acme"}}
  </script>
</head>
<body>
  <h1 class="title">Hello rendered world</h1>
</body>
</html>
"""


def _portal(tmp_path):
    path = tmp_path / "p.yml"
    path.write_text(_PORTAL_YAML, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _job(portal_id="pw", external_id="abc"):
    return ScrapeListingJob(
        portal_id=portal_id,
        listing_url="https://spa.example.com/jobs/abc",
        canonical_url="https://spa.example.com/jobs/abc",
        external_id=external_id,
        driver="playwright",
        run_id="r",
    )


def test_playwright_driver_extracts_via_fake_fetcher(tmp_path) -> None:
    portal = _portal(tmp_path)
    fetcher = FakePageFetcher(pages={"https://spa.example.com/jobs/abc": _RENDERED_PAGE})
    driver = PlaywrightScraperDriver(
        FakeHttpClient(),
        clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc),
        fetcher=fetcher,
    )
    result = driver.scrape(_job(), portal)
    assert result.raw == {
        "title": "Hello rendered world",
        "company": "Acme",
        "source": "pw",
    }
    assert result.driver == "playwright"
    assert result.content_hash.startswith("sha256:")
    # Verify the wait_for_selector + wait_until config was passed through.
    assert fetcher.calls == [
        ("https://spa.example.com/jobs/abc", "h1.title", "networkidle"),
    ]


def test_playwright_driver_close_releases_fetcher(tmp_path) -> None:
    portal = _portal(tmp_path)
    fetcher = FakePageFetcher(pages={"https://spa.example.com/jobs/abc": _RENDERED_PAGE})
    driver = PlaywrightScraperDriver(FakeHttpClient(), fetcher=fetcher)
    driver.scrape(_job(), portal)
    driver.close()
    assert fetcher.close_calls == 1


def test_playwright_driver_raises_on_http_error(tmp_path) -> None:
    portal = _portal(tmp_path)
    fetcher = FakePageFetcher(pages={})  # any URL -> status 404
    driver = PlaywrightScraperDriver(FakeHttpClient(), fetcher=fetcher)
    with pytest.raises(RuntimeError):
        driver.scrape(_job(), portal)


def test_playwright_driver_close_without_fetcher_is_safe(tmp_path) -> None:
    driver = PlaywrightScraperDriver(FakeHttpClient())
    driver.close()  # should not raise even though no fetcher was ever built


_AUTH_PORTAL_YAML = """
version: 1
portals:
  - id: pw-auth
    name: PW Auth
    base_url: https://spa.example.com
    default_driver: playwright
    request:
      user_agent: "test-ua"
      headers:
        X-Tenant: acme
      auth:
        type: bearer_env
        token_env: ACME_TOKEN
    discovery:
      full:
        start_urls: ["/jobs"]
        listing_links:
          selector: "a.card"
    scraping:
      driver: playwright
      detail_url_template: "/jobs/{external_id}"
      fields:
        title: { selector: "h1", value: text }
"""


def test_playwright_driver_propagates_bearer_auth(tmp_path, monkeypatch) -> None:
    """Playwright contexts must see the same Authorization header that the
    httpx scraper paths build from ``portal.request.auth``. Without this,
    authenticated JS-rendered portals fail despite the config contract."""

    path = tmp_path / "p.yml"
    path.write_text(_AUTH_PORTAL_YAML, encoding="utf-8")
    monkeypatch.setenv("ACME_TOKEN", "tok-xyz")
    portal = load_portal_config(path, env={"ACME_TOKEN": "tok-xyz"}).portals[0]

    driver = PlaywrightScraperDriver(FakeHttpClient())
    fetcher = driver._ensure_fetcher(portal)
    # Bearer header from auth.token_env, plus the static X-Tenant header.
    assert fetcher._extra_headers.get("Authorization") == "Bearer tok-xyz"
    assert fetcher._extra_headers.get("X-Tenant") == "acme"
