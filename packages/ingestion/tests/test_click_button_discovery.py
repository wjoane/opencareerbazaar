"""Tests for browser-driven discovery with click_button pagination."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.discovery.service import DiscoveryService
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse


@dataclass
class FakeListingPageBrowser:
    """Scripted ListingPageBrowser for tests.

    ``pages`` is the ordered list of (url, html) tuples returned in
    succession. The first ``navigate()`` returns pages[0]; each subsequent
    ``click_next()`` advances the index.
    """

    pages: list[tuple[str, str]]
    index: int = 0
    closed: bool = False
    click_calls: list[tuple[str, str | None]] = field(default_factory=list)
    fail_click_after: int | None = None  # simulate disabled button

    def navigate(
        self, url, *, wait_for_selector=None, wait_until="domcontentloaded", timeout_ms=30_000
    ):
        # Find the first page whose url matches; if not found use page[0]
        for i, (page_url, _html) in enumerate(self.pages):
            if page_url == url:
                self.index = i
                break
        return self._current_response()

    def content(self):
        return self._current_response()

    def click_next(self, selector, *, wait_for_selector=None, timeout_ms=30_000):
        self.click_calls.append((selector, wait_for_selector))
        if self.fail_click_after is not None and len(self.click_calls) > self.fail_click_after:
            return False
        if self.index + 1 >= len(self.pages):
            return False  # disabled / end of pagination
        self.index += 1
        return True

    def close(self):
        self.closed = True

    def _current_response(self):
        url, html = self.pages[self.index]
        return HttpResponse(
            status_code=200,
            final_url=url,
            headers={"content-type": "text/html"},
            content=html.encode("utf-8"),
        )


_PORTAL_YAML = """
version: 1
portals:
  - id: spa
    name: SPA portal
    base_url: https://spa.example.com
    default_driver: playwright
    discovery:
      start_urls: ["/board?page=1"]
      listing_links:
        selector: "a.card"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
      browser:
        wait_for_selector: "a.card"
        wait_until: domcontentloaded
      pagination:
        strategy: click_button
        next_selector: "button:has(i.icon-angleRight)"
        wait_for_selector: "a.card"
        max_pages: 4
    scraping:
      driver: playwright
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""


def _portal(tmp_path, yaml_text: str = _PORTAL_YAML):
    path = tmp_path / "p.yml"
    path.write_text(yaml_text, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _card_html(slugs: list[str], page_url: str) -> tuple[str, str]:
    body = (
        "<html><body>"
        + "".join(f'<a class="card" href="/jobs/{s}">job</a>' for s in slugs)
        + "</body></html>"
    )
    return page_url, body


def _service(browser):
    return DiscoveryService(
        FakeHttpClient(),
        clock=lambda: datetime(2026, 5, 15, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
        listing_browser_factory=lambda portal: browser,
    )


def test_click_button_paginates_across_pages(tmp_path) -> None:
    portal = _portal(tmp_path)
    browser = FakeListingPageBrowser(
        pages=[
            _card_html(["a1", "a2"], "https://spa.example.com/board?page=1"),
            _card_html(["b1", "b2"], "https://spa.example.com/board?page=2"),
            _card_html(["c1"], "https://spa.example.com/board?page=3"),
        ]
    )
    service = _service(browser)
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a1", "a2", "b1", "b2", "c1"]
    # Three pages -> three click attempts: two successful + a final probe
    # after the last page that the fake browser reports as no-more-pages.
    assert len(browser.click_calls) == 3
    assert browser.click_calls[0] == ("button:has(i.icon-angleRight)", "a.card")
    assert browser.closed is True


def test_click_button_stops_when_button_disabled(tmp_path) -> None:
    portal = _portal(tmp_path)
    browser = FakeListingPageBrowser(
        pages=[
            _card_html(["a1"], "https://spa.example.com/board?page=1"),
            _card_html(["b1"], "https://spa.example.com/board?page=2"),
        ],
        # After 1 successful click, the button is reported as disabled.
        fail_click_after=1,
    )
    service = _service(browser)
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a1", "b1"]
    # 2 click attempts: 1 successful + 1 reporting "no eligible button".
    assert len(browser.click_calls) == 2


def test_click_button_respects_max_pages(tmp_path) -> None:
    """max_pages only bounds incremental runs — a full run ignores it."""
    yaml_text = _PORTAL_YAML.replace("max_pages: 4", "max_pages: 2")
    portal = _portal(tmp_path, yaml_text)
    browser = FakeListingPageBrowser(
        pages=[
            _card_html(["a1"], "https://spa.example.com/board?page=1"),
            _card_html(["b1"], "https://spa.example.com/board?page=2"),
            _card_html(["c1"], "https://spa.example.com/board?page=3"),
        ]
    )
    service = _service(browser)
    result = service.run_incremental(portal)
    assert [listing.external_id for listing in result.listings] == ["a1", "b1"]


def test_full_run_ignores_max_pages(tmp_path) -> None:
    yaml_text = _PORTAL_YAML.replace("max_pages: 4", "max_pages: 2")
    portal = _portal(tmp_path, yaml_text)
    browser = FakeListingPageBrowser(
        pages=[
            _card_html(["a1"], "https://spa.example.com/board?page=1"),
            _card_html(["b1"], "https://spa.example.com/board?page=2"),
            _card_html(["c1"], "https://spa.example.com/board?page=3"),
        ]
    )
    service = _service(browser)
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a1", "b1", "c1"]


def test_click_button_stops_when_empty_dedupe(tmp_path) -> None:
    portal = _portal(tmp_path)
    # Page 2 has the same listing as page 1 — stop_when_empty (no-new) halts.
    browser = FakeListingPageBrowser(
        pages=[
            _card_html(["a1"], "https://spa.example.com/board?page=1"),
            _card_html(["a1"], "https://spa.example.com/board?page=2"),
            _card_html(["c1"], "https://spa.example.com/board?page=3"),
        ]
    )
    service = _service(browser)
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a1"]


def test_max_listings_caps_browser_run(tmp_path) -> None:
    """max_listings only bounds incremental runs — a full run ignores it."""
    yaml_text = _PORTAL_YAML.replace(
        "        max_pages: 4",
        "        max_pages: 4\n      max_listings: 3",
    )
    portal = _portal(tmp_path, yaml_text)
    browser = FakeListingPageBrowser(
        pages=[
            _card_html(["a1", "a2"], "https://spa.example.com/board?page=1"),
            _card_html(["b1", "b2"], "https://spa.example.com/board?page=2"),
        ]
    )
    service = _service(browser)
    result = service.run_incremental(portal)
    assert [listing.external_id for listing in result.listings] == ["a1", "a2", "b1"]
    assert browser.closed is True


def test_click_button_implies_browser_block(tmp_path) -> None:
    """Setting strategy=click_button without an explicit browser block
    should still route through browser-driven discovery (defaults injected)."""

    yaml_text = _PORTAL_YAML.replace(
        '      browser:\n        wait_for_selector: "a.card"\n        wait_until: domcontentloaded\n',
        "",
    )
    portal = _portal(tmp_path, yaml_text)
    assert portal.discovery.requires_browser is True
    browser = FakeListingPageBrowser(
        pages=[_card_html(["a1"], "https://spa.example.com/board?page=1")]
    )
    service = _service(browser)
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a1"]
