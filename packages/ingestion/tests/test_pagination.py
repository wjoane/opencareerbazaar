from datetime import datetime, timezone

import pytest

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.discovery.service import DiscoveryFetchError, DiscoveryService
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse


def _html_response(url: str, body: str, status: int = 200) -> HttpResponse:
    return HttpResponse(
        status_code=status,
        final_url=url,
        headers={"content-type": "text/html"},
        content=body.encode("utf-8"),
    )


_HTML_PORTAL_YAML = """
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
        max_pages: 4
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title:
          selector: "h1"
          value: text
"""


def _portal(tmp_path, yaml_text: str = _HTML_PORTAL_YAML):
    path = tmp_path / "p.yml"
    path.write_text(yaml_text, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _card(slug: str) -> str:
    return f'<a class="job-card" href="/jobs/{slug}">{slug}</a>'


def test_incremental_walks_until_max_pages(tmp_path) -> None:
    """max_pages only bounds incremental runs."""
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/", _html_response("https://board.example.com/", _card("a"))
    )
    http.register(
        "https://board.example.com/page/2",
        _html_response("https://board.example.com/page/2", _card("b")),
    )
    http.register(
        "https://board.example.com/page/3",
        _html_response("https://board.example.com/page/3", _card("c")),
    )
    http.register(
        "https://board.example.com/page/4",
        _html_response("https://board.example.com/page/4", _card("d")),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_incremental(portal)
    assert [listing.external_id for listing in result.listings] == ["a", "b", "c", "d"]
    assert result.fetched_urls == [
        "https://board.example.com/",
        "https://board.example.com/page/2",
        "https://board.example.com/page/3",
        "https://board.example.com/page/4",
    ]


def test_full_run_ignores_max_pages_and_stops_only_when_empty(tmp_path) -> None:
    """A full sweep paginates past max_pages, stopping only on an empty page."""
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/", _html_response("https://board.example.com/", _card("a"))
    )
    http.register(
        "https://board.example.com/page/2",
        _html_response("https://board.example.com/page/2", _card("b")),
    )
    http.register(
        "https://board.example.com/page/3",
        _html_response("https://board.example.com/page/3", _card("c")),
    )
    http.register(
        "https://board.example.com/page/4",
        _html_response("https://board.example.com/page/4", _card("d")),
    )
    # max_pages is 4 — a full run must still fetch page 5 and stop there
    # only because it contributes zero new listings.
    http.register(
        "https://board.example.com/page/5",
        _html_response("https://board.example.com/page/5", "<html><body>nothing</body></html>"),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a", "b", "c", "d"]
    assert result.fetched_urls[-1] == "https://board.example.com/page/5"


def test_page_param_stops_when_empty(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/", _html_response("https://board.example.com/", _card("a"))
    )
    http.register(
        "https://board.example.com/page/2",
        _html_response("https://board.example.com/page/2", _card("b")),
    )
    # page 3 has no job-card matches — pagination should halt before page 4
    http.register(
        "https://board.example.com/page/3",
        _html_response("https://board.example.com/page/3", "<html><body>nothing</body></html>"),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a", "b"]
    assert "https://board.example.com/page/4" not in result.fetched_urls


def test_page_param_stops_on_4xx(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/", _html_response("https://board.example.com/", _card("a"))
    )
    http.register(
        "https://board.example.com/page/2",
        _html_response("https://board.example.com/page/2", "not found", status=404),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a"]


def test_next_link_strategy(tmp_path) -> None:
    yaml_text = _HTML_PORTAL_YAML.replace(
        '      pagination:\n        strategy: page_param\n        url_template: "/page/{page}"\n        start_page: 2\n        max_pages: 4',
        '      pagination:\n        strategy: next_link\n        next_selector: "a.next"\n        max_pages: 5',
    )
    portal = _portal(tmp_path, yaml_text)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/",
        _html_response(
            "https://board.example.com/",
            _card("a") + '<a class="next" href="/page/2">Next</a>',
        ),
    )
    http.register(
        "https://board.example.com/page/2",
        _html_response(
            "https://board.example.com/page/2",
            _card("b") + '<a class="next" href="/page/3">Next</a>',
        ),
    )
    http.register(
        "https://board.example.com/page/3",
        _html_response("https://board.example.com/page/3", _card("c")),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["a", "b", "c"]


def test_pagination_stops_when_page_yields_no_new(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/",
        _html_response("https://board.example.com/", _card("a") + _card("b")),
    )
    # page 2 returns the same job-cards as page 1 (a common broken-pagination
    # behavior) — stop_when_empty (new-listings semantics) should halt.
    http.register(
        "https://board.example.com/page/2",
        _html_response("https://board.example.com/page/2", _card("a") + _card("b")),
    )
    http.register(
        "https://board.example.com/page/3",
        _html_response("https://board.example.com/page/3", _card("c")),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_full(portal)
    assert sorted(listing.external_id for listing in result.listings) == ["a", "b"]
    assert "https://board.example.com/page/3" not in result.fetched_urls


def test_pagination_dedupes_overlapping_pages(tmp_path) -> None:
    # Capped at max_pages=4 (an incremental run) — dedup logic is
    # identical for full runs, it just isn't bounded by max_pages there.
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    # Same job appears on / and on /page/2 — should be emitted once.
    http.register(
        "https://board.example.com/",
        _html_response("https://board.example.com/", _card("a") + _card("b")),
    )
    http.register(
        "https://board.example.com/page/2",
        _html_response("https://board.example.com/page/2", _card("b") + _card("c")),
    )
    http.register(
        "https://board.example.com/page/3",
        _html_response("https://board.example.com/page/3", _card("d")),
    )
    http.register(
        "https://board.example.com/page/4",
        _html_response("https://board.example.com/page/4", _card("e")),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_incremental(portal)
    assert [listing.external_id for listing in result.listings] == ["a", "b", "c", "d", "e"]


def test_incremental_stop_when_seen_halts_pagination(tmp_path) -> None:
    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/",
        _html_response("https://board.example.com/", _card("new1") + _card("seen-id")),
    )
    # page 2 should never be fetched because stop_when_seen fires on page 1.
    http.register(
        "https://board.example.com/page/2",
        _html_response("https://board.example.com/page/2", _card("never")),
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_incremental(portal, seen_external_ids={"seen-id"})
    assert [listing.external_id for listing in result.listings] == ["new1"]
    assert "https://board.example.com/page/2" not in result.fetched_urls


def _two_feeds(tmp_path):
    return _portal(
        tmp_path, _HTML_PORTAL_YAML.replace('start_urls: ["/"]', 'start_urls: ["/a", "/b"]')
    )


def test_seen_listing_ends_only_its_own_start_url(tmp_path) -> None:
    """Each start URL can be a separate feed with its own new listings."""
    http = FakeHttpClient()
    for feed, slug in (("a", "old"), ("b", "new")):
        url = f"https://board.example.com/{feed}"
        http.register(url, _html_response(url, _card(slug)))
    http.register(
        "https://board.example.com/page/2", _html_response("https://board.example.com/page/2", "")
    )
    run = DiscoveryService(http).run_incremental(_two_feeds(tmp_path), seen_external_ids={"old"})
    assert [listing.external_id for listing in run.listings] == ["new"]


def test_run_fails_when_no_start_url_answers(tmp_path) -> None:
    http = FakeHttpClient()
    for feed in ("a", "b"):
        url = f"https://board.example.com/{feed}"
        http.register(url, _html_response(url, "denied", status=403))
    with pytest.raises(DiscoveryFetchError, match="HTTP 403 from https://board.example.com/a"):
        DiscoveryService(http).run_full(_two_feeds(tmp_path))


def test_run_continues_when_one_start_url_answers(tmp_path) -> None:
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/a",
        _html_response("https://board.example.com/a", "denied", status=403),
    )
    http.register(
        "https://board.example.com/b", _html_response("https://board.example.com/b", _card("x"))
    )
    http.register(
        "https://board.example.com/page/2", _html_response("https://board.example.com/page/2", "")
    )
    assert len(DiscoveryService(http).run_full(_two_feeds(tmp_path)).listings) == 1
