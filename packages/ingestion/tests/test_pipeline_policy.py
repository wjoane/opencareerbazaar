"""The pipeline must route every HTTP fetch through the crawler policy.

If a future change accidentally hands the raw ``HttpClient`` to discovery
or to a scraper driver, the documented rate-limit + robots.txt controls
would be silently skipped. This test pins the wiring.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from jobfitengine_ingestion.config import PortalConfig, load_portal_config
from jobfitengine_ingestion.http import FakeHttpClient, HttpClient, HttpResponse
from jobfitengine_ingestion.pipeline import IngestionPipeline
from jobfitengine_ingestion.storage.filesystem import FilesystemArtifactStore

_PORTAL_YAML = """
version: 1
portals:
  - id: lever-policy
    name: Lever policy
    base_url: https://api.lever.co
    default_driver: json_api
    rate_limit:
      requests_per_minute: 600
      concurrency: 1
    discovery:
      full:
        start_urls: ["/board"]
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "hostedUrl"
    scraping:
      driver: json_api
      detail_url_template: "/board/{external_id}"
      fields:
        title: "title"
"""


class _RecordingHttpClient:
    def __init__(self, base: HttpClient) -> None:
        self._base = base
        self.urls: list[str] = []

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.urls.append(url)
        return self._base.get(url, headers=headers)


def test_pipeline_routes_discovery_and_scrape_through_policy(tmp_path: Path) -> None:
    """Every fetch — discovery board + per-listing detail — must traverse
    the policy wrapper produced by ``policy_factory``."""

    config_path = tmp_path / "p.yml"
    config_path.write_text(_PORTAL_YAML, encoding="utf-8")
    portal = load_portal_config(config_path, env={}).portals[0]

    http = FakeHttpClient()
    http.register_json(
        "https://api.lever.co/board",
        [{"id": "1", "hostedUrl": "https://api.lever.co/board/1", "title": "A"}],
    )
    http.register_json(
        "https://api.lever.co/board/1",
        {"id": "1", "title": "A"},
    )

    recorder: list[_RecordingHttpClient] = []

    def policy_factory(p: PortalConfig, base: HttpClient) -> HttpClient:
        wrapper = _RecordingHttpClient(base)
        recorder.append(wrapper)
        return wrapper

    store = FilesystemArtifactStore(tmp_path / "raw", snapshot_id_factory=lambda: "snap")
    pipeline = IngestionPipeline(
        http=http,
        store=store,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        policy_factory=policy_factory,
    )
    pipeline.run_full(portal)

    assert recorder, "policy_factory was never invoked"
    seen = recorder[0].urls
    # Discovery board fetch (first), then per-listing detail.
    assert "https://api.lever.co/board" in seen
    assert "https://api.lever.co/board/1" in seen
