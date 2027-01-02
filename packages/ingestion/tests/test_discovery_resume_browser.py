"""Tests for DiscoveryService's on_page callback and resume_state (browser path)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.discovery.service import DiscoveryService
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse


@dataclass
class _FakeListingPageBrowser:
    """Minimal scripted ListingPageBrowser — see test_click_button_discovery.py
    for the fuller fixture this mirrors."""

    pages: list[tuple[str, str]]
    index: int = 0
    click_calls: int = 0

    def navigate(
        self, url, *, wait_for_selector=None, wait_until="domcontentloaded", timeout_ms=30_000
    ):
        for i, (page_url, _html) in enumerate(self.pages):
            if page_url == url:
                self.index = i
                break
        return self._current_response()

    def content(self):
        return self._current_response()

    def click_next(self, selector, *, wait_for_selector=None, timeout_ms=30_000):
        self.click_calls += 1
        if self.index + 1 >= len(self.pages):
            return False
        self.index += 1
        return True

    def close(self):
        pass

    def _current_response(self):
        url, html = self.pages[self.index]
        return HttpResponse(
            status_code=200,
            final_url=url,
            headers={"content-type": "text/html"},
            content=html.encode("utf-8"),
        )


_SPA_YAML = """
version: 1
portals:
  - id: spa
    name: SPA
    base_url: https://spa.example.com
    default_driver: playwright
    discovery:
      start_urls: ["/board?page=1"]
      listing_links:
        selector: "a.card"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
      browser:
        wait_for_selector: "a.card"
      pagination:
        strategy: click_button
        next_selector: "button.next"
        wait_for_selector: "a.card"
    scraping:
      driver: playwright
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""


_SINGLE_PAGE_YAML = """
version: 1
portals:
  - id: single-page
    name: Single Page
    base_url: https://single.example.com
    default_driver: playwright
    discovery:
      start_urls: ["/board"]
      listing_links:
        selector: "a.card"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
      browser:
        wait_for_selector: "a.card"
    scraping:
      driver: playwright
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""


def _single_page_portal(tmp_path):
    path = tmp_path / "p.yml"
    path.write_text(_SINGLE_PAGE_YAML, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _spa_card(slugs: list[str], page_url: str) -> tuple[str, str]:
    body = (
        "<html><body>"
        + "".join(f'<a class="card" href="/jobs/{s}">job</a>' for s in slugs)
        + "</body></html>"
    )
    return page_url, body


def _spa_portal(tmp_path):
    path = tmp_path / "p.yml"
    path.write_text(_SPA_YAML, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _spa_service(browser: _FakeListingPageBrowser) -> DiscoveryService:
    return DiscoveryService(
        FakeHttpClient(),
        clock=lambda: datetime(2026, 7, 1, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
        listing_browser_factory=lambda portal: browser,
    )


def test_browser_on_page_reports_page_index_cursor(tmp_path) -> None:
    portal = _spa_portal(tmp_path)
    browser = _FakeListingPageBrowser(
        pages=[
            _spa_card(["a1"], "https://spa.example.com/board?page=1"),
            _spa_card(["b1"], "https://spa.example.com/board?page=2"),
        ]
    )
    resume_states: list[dict] = []
    service = _spa_service(browser)
    service.run_full(portal, on_page=lambda listings, resume: resume_states.append(resume))
    assert resume_states == [
        {
            "start_url_index": 0,
            "page_index": 1,
            "page": {"index": 0, "url": "https://spa.example.com/board?page=1"},
        },
        {
            "start_url_index": 0,
            "page_index": 2,
            "page": {"index": 1, "url": "https://spa.example.com/board?page=2"},
        },
    ]


def test_browser_resume_fast_forwards_without_persisting(tmp_path) -> None:
    portal = _spa_portal(tmp_path)
    browser = _FakeListingPageBrowser(
        pages=[
            _spa_card(["a1"], "https://spa.example.com/board?page=1"),
            _spa_card(["b1"], "https://spa.example.com/board?page=2"),
            _spa_card(["c1"], "https://spa.example.com/board?page=3"),
        ]
    )
    calls: list[list[str]] = []
    service = _spa_service(browser)
    result = service.run_full(
        portal,
        resume_state={"start_url_index": 0, "page_index": 1},
        on_page=lambda listings, resume: calls.append(
            [listing.external_id for listing in listings]
        ),
    )
    # Page 1 ("a1") was already processed before the kill — fast-forwarded
    # with no callback. Real work resumes at page 2.
    assert calls == [["b1"], ["c1"]]
    assert [listing.external_id for listing in result.listings] == ["b1", "c1"]


def test_browser_resume_guards_against_missing_pagination(tmp_path) -> None:
    # A portal with browser-driven discovery but no pagination block still
    # absorbs its one page and fires on_page before the "no pagination ->
    # stop" check runs. A kill in the narrow window after that persists a
    # resume_state of page_index=1, then the next run resumes with
    # fast_forward_pages=1 against stage.pagination is None. Without the
    # guard on the fast-forward while-loop, this crashes with an
    # AssertionError from _advance_browser_page instead of degrading
    # gracefully by skipping fast-forward and simply re-walking page 1.
    portal = _single_page_portal(tmp_path)
    browser = _FakeListingPageBrowser(
        pages=[
            _spa_card(["a1"], "https://single.example.com/board"),
        ]
    )
    service = _spa_service(browser)
    result = service.run_full(
        portal,
        resume_state={"start_url_index": 0, "page_index": 1},
    )
    assert [listing.external_id for listing in result.listings] == ["a1"]


def test_no_resume_state_behaves_identically_to_today(tmp_path) -> None:
    portal = _spa_portal(tmp_path)
    browser = _FakeListingPageBrowser(
        pages=[
            _spa_card(["a1"], "https://spa.example.com/board?page=1"),
            _spa_card(["b1"], "https://spa.example.com/board?page=2"),
        ]
    )
    service = _spa_service(browser)
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a1", "b1"]
