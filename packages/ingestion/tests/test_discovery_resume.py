"""Tests for DiscoveryService's on_page callback and resume_state (HTTP path).

Browser-path callback/resume behavior lives in test_discovery_resume_browser.py.
"""

from __future__ import annotations

from datetime import datetime, timezone

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.discovery.service import DiscoveryService
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse

_PAGED_YAML = """
version: 1
portals:
  - id: hpaged
    name: HTML paged
    base_url: https://board.example.com
    default_driver: html
    discovery:
      start_urls: ["/"]
      listing_links:
        selector: "a.job-card"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
      pagination:
        strategy: page_param
        url_template: "/page/{page}"
        start_page: 2
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""

_MULTI_START_YAML = """
version: 1
portals:
  - id: hmulti
    name: HTML multi
    base_url: https://board.example.com
    default_driver: html
    discovery:
      start_urls: ["/eng", "/sales"]
      listing_links:
        selector: "a.job-card"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""

_MULTI_START_PAGED_YAML = """
version: 1
portals:
  - id: hmultipaged
    name: HTML multi paged
    base_url: https://board.example.com
    default_driver: html
    discovery:
      start_urls: ["/eng/", "/sales/"]
      listing_links:
        selector: "a.job-card"
        external_id_pattern: "/jobs/(?P<id>[^/?#]+)"
      pagination:
        strategy: page_param
        url_template: "page/{page}"
        start_page: 2
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""


def _html_response(url: str, body: str) -> HttpResponse:
    return HttpResponse(
        status_code=200,
        final_url=url,
        headers={"content-type": "text/html"},
        content=body.encode("utf-8"),
    )


def _card(slug: str) -> str:
    return f'<a class="job-card" href="/jobs/{slug}">{slug}</a>'


def _portal(tmp_path, yaml_text: str = _PAGED_YAML):
    path = tmp_path / "p.yml"
    path.write_text(yaml_text, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _http_with_three_pages() -> FakeHttpClient:
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/",
        _html_response("https://board.example.com/", _card("a") + _card("b")),
    )
    http.register(
        "https://board.example.com/page/2",
        _html_response("https://board.example.com/page/2", _card("c")),
    )
    http.register(
        "https://board.example.com/page/3",
        _html_response("https://board.example.com/page/3", "<html><body>nothing</body></html>"),
    )
    return http


def _service(http: FakeHttpClient) -> DiscoveryService:
    return DiscoveryService(
        http, clock=lambda: datetime(2026, 7, 1, tzinfo=timezone.utc), run_id_factory=lambda: "r"
    )


def test_on_page_is_invoked_once_per_page_with_only_that_pages_listings(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = _http_with_three_pages()
    calls: list[list[str]] = []
    service = _service(http)
    service.run_full(
        portal,
        on_page=lambda listings, resume: calls.append(
            [listing.external_id for listing in listings]
        ),
    )
    # Page 3 yields nothing new but still fires, so per-page stats can
    # record the empty page that terminated the walk.
    assert calls == [["a", "b"], ["c"], []]


def test_on_page_resume_state_carries_the_next_url(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = _http_with_three_pages()
    resume_states: list[dict] = []
    service = _service(http)
    service.run_full(portal, on_page=lambda listings, resume: resume_states.append(resume))
    assert resume_states[0] == {
        "start_url_index": 0,
        "next_url": "https://board.example.com/page/2",
        "page_index": 1,
        "page": {"index": 0, "url": "https://board.example.com/"},
    }
    # PageParamStrategy is pure — it computes the next templated URL from
    # page_index alone, with no knowledge that page 3 turns out empty. A
    # resume from this cursor will fetch page 3 for real and stop there
    # (one harmless extra request), rather than needing a look-ahead fetch
    # to pre-verify emptiness.
    assert resume_states[1] == {
        "start_url_index": 0,
        "next_url": "https://board.example.com/page/3",
        "page_index": 2,
        "page": {"index": 1, "url": "https://board.example.com/page/2"},
    }
    assert resume_states[2] == {
        "start_url_index": 0,
        "next_url": None,
        "page_index": 3,
        "page": {"index": 2, "url": "https://board.example.com/page/3"},
    }


def test_resume_state_starts_the_walk_at_the_given_next_url(tmp_path) -> None:
    """A resume_state pointing at page 3 must not re-fetch pages 1-2."""
    portal = _portal(tmp_path)
    http = _http_with_three_pages()
    service = _service(http)
    result = service.run_full(
        portal,
        resume_state={"start_url_index": 0, "next_url": "https://board.example.com/page/3"},
    )
    assert result.fetched_urls == ["https://board.example.com/page/3"]
    assert result.listings == []
    assert len(http.calls) == 1


def test_resume_continues_pagination_past_the_first_recovered_page(tmp_path) -> None:
    """Regression test for the page_index resume bug.

    Without seeding ``page_index`` from ``resume_state``, ``PageParamStrategy``
    recomputes the same page it just resumed to, tripping the same-URL loop
    guard and truncating the walk to exactly one page. Resuming at page 2
    with the correct ``page_index: 1`` must continue on to page 3.
    """
    portal = _portal(tmp_path)
    http = _http_with_three_pages()
    service = _service(http)
    result = service.run_full(
        portal,
        resume_state={
            "start_url_index": 0,
            "next_url": "https://board.example.com/page/2",
            "page_index": 1,
        },
    )
    assert [c[0] for c in http.calls] == [
        "https://board.example.com/page/2",
        "https://board.example.com/page/3",
    ]
    assert [listing.external_id for listing in result.listings] == ["c"]


def test_resume_skips_fully_completed_start_urls(tmp_path) -> None:
    portal = _portal(tmp_path, _MULTI_START_YAML)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/eng",
        _html_response("https://board.example.com/eng", _card("e1")),
    )
    http.register(
        "https://board.example.com/sales",
        _html_response("https://board.example.com/sales", _card("s1")),
    )
    service = _service(http)
    result = service.run_full(portal, resume_state={"start_url_index": 1, "next_url": None})
    assert [listing.external_id for listing in result.listings] == ["s1"]
    assert [c[0] for c in http.calls] == ["https://board.example.com/sales"]


def test_resume_mid_pagination_within_a_non_first_start_url(tmp_path) -> None:
    """Regression test: resuming at a non-zero start_url_index must also
    restore that start_url's own pagination cursor, not just skip earlier
    start_urls entirely (the case covered by test_resume_skips_fully_completed_start_urls)."""
    portal = _portal(tmp_path, _MULTI_START_PAGED_YAML)
    http = FakeHttpClient()
    # /eng/ is deliberately not registered — resume must never touch it.
    http.register(
        "https://board.example.com/sales/page/2",
        _html_response("https://board.example.com/sales/page/2", _card("s2")),
    )
    http.register(
        "https://board.example.com/sales/page/3",
        _html_response(
            "https://board.example.com/sales/page/3", "<html><body>nothing</body></html>"
        ),
    )
    service = _service(http)
    result = service.run_full(
        portal,
        resume_state={
            "start_url_index": 1,
            "next_url": "https://board.example.com/sales/page/2",
            "page_index": 1,
        },
    )
    assert [c[0] for c in http.calls] == [
        "https://board.example.com/sales/page/2",
        "https://board.example.com/sales/page/3",
    ]
    assert [listing.external_id for listing in result.listings] == ["s2"]


def test_no_on_page_passed_behaves_identically_to_today(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = _http_with_three_pages()
    service = _service(http)
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a", "b", "c"]
