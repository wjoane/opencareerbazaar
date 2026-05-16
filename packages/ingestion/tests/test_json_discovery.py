# pylint: disable=duplicate-code  # YAML portal fixtures intentionally repeat across tests
from datetime import datetime, timezone

from jobfitengine_ingestion.config import load_portal_config
from jobfitengine_ingestion.discovery.service import DiscoveryService
from jobfitengine_ingestion.http import FakeHttpClient


def _portal_yaml(items_path: str = "$") -> str:
    return f"""
version: 1
portals:
  - id: demo
    name: Demo
    base_url: https://api.example.com
    default_driver: json_api
    discovery:
      full:
        start_urls: ["/board"]
        items_path: "{items_path}"
        external_id_path: "id"
        listing_url_path: "url"
        posted_at_path: "publishedAt"
      incremental:
        interval_minutes: 15
        start_urls: ["/board"]
        items_path: "{items_path}"
        external_id_path: "id"
        listing_url_path: "url"
        stop_when_seen: true
    scraping:
      driver: json_api
      detail_url_template: "/board/{{external_id}}"
      fields:
        title: "title"
"""


def _load(tmp_path, items_path: str = "$"):
    path = tmp_path / "p.yml"
    path.write_text(_portal_yaml(items_path), encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def test_full_scan_yields_listings(tmp_path) -> None:
    portal = _load(tmp_path)
    http = FakeHttpClient()
    http.register_json(
        "https://api.example.com/board",
        [
            {"id": "1", "url": "https://api.example.com/jobs/1", "publishedAt": "2026-05-01T00:00:00Z"},
            {"id": "2", "url": "/jobs/2"},
        ],
    )

    fixed = datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc)
    service = DiscoveryService(http, clock=lambda: fixed, run_id_factory=lambda: "run-1")
    result = service.run_full(portal)

    assert [listing.external_id for listing in result.listings] == ["1", "2"]
    # Both ``listing_url`` and ``canonical_url`` are absolute. A relative
    # JSON ``url`` field (``/jobs/2``) must be resolved against the
    # source page URL so downstream html/playwright scrapers and the
    # raw artifact see a single, navigable URL — matching the
    # already-correct behaviour of the html and rss discovery paths.
    assert result.listings[1].listing_url == "https://api.example.com/jobs/2"
    assert result.listings[1].canonical_url == "https://api.example.com/jobs/2"
    assert result.listings[0].listing_url == "https://api.example.com/jobs/1"
    assert result.listings[0].posted_at is not None
    assert result.run_id == "run-1"


def test_full_scan_supports_items_path_under_root(tmp_path) -> None:
    portal = _load(tmp_path, items_path="jobs")
    http = FakeHttpClient()
    http.register_json(
        "https://api.example.com/board",
        {"jobs": [{"id": "x", "url": "https://api.example.com/jobs/x"}]},
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_full(portal)
    assert [listing.external_id for listing in result.listings] == ["x"]


def test_incremental_stops_on_seen_id(tmp_path) -> None:
    portal = _load(tmp_path)
    http = FakeHttpClient()
    http.register_json(
        "https://api.example.com/board",
        [
            {"id": "new", "url": "/jobs/new"},
            {"id": "seen", "url": "/jobs/seen"},
            {"id": "older", "url": "/jobs/older"},
        ],
    )
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    result = service.run_incremental(portal, seen_external_ids={"seen"})
    assert [listing.external_id for listing in result.listings] == ["new"]


def test_discovery_caches_fetched_responses(tmp_path) -> None:
    portal = _load(tmp_path)
    http = FakeHttpClient()
    http.register_json("https://api.example.com/board", [{"id": "1", "url": "/jobs/1"}])
    service = DiscoveryService(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        run_id_factory=lambda: "r",
    )
    service.run_full(portal)
    assert "https://api.example.com/board" in service.fetch_cache
    assert len(http.calls) == 1
