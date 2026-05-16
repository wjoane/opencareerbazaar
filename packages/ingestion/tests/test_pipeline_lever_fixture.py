"""Pipeline test against a recorded Lever-shaped board response.

The fixture is hand-curated to match the JSON shape returned by
``https://api.lever.co/v0/postings/{site}?mode=json`` and the per-posting
endpoint, so this test exercises the same code paths as the live CLI demo
without touching the network.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from jobfitengine_ingestion.config import load_portal_config
from jobfitengine_ingestion.http import FakeHttpClient
from jobfitengine_ingestion.pipeline import IngestionPipeline
from jobfitengine_ingestion.storage.filesystem import FilesystemArtifactStore

_PORTAL_YAML = """
version: 1
portals:
  - id: lever-test
    name: Lever test
    base_url: https://api.lever.co
    default_driver: json_api
    discovery:
      full:
        start_urls: ["/v0/postings/lever?mode=json"]
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "hostedUrl"
        posted_at_path: "createdAt"
    scraping:
      driver: json_api
      detail_url_template: "/v0/postings/lever/{external_id}?mode=json"
      fields:
        title: "text"
        company: { literal: "Lever" }
        location: "categories.location"
        team: "categories.team"
        commitment: "categories.commitment"
        description_html: "description"
        description_plain: "descriptionPlain"
        apply_url: "applyUrl"
        posted_at: "createdAt"
"""


def test_pipeline_runs_against_lever_fixture(
    tmp_path: Path, load_fixture, passthrough_policy
) -> None:
    config_path = tmp_path / "p.yml"
    config_path.write_text(_PORTAL_YAML, encoding="utf-8")
    portal = load_portal_config(config_path, env={}).portals[0]

    board = load_fixture("lever_board.json")
    http = FakeHttpClient()
    http.register_json("https://api.lever.co/v0/postings/lever?mode=json", board)
    for item in board:
        http.register_json(
            f"https://api.lever.co/v0/postings/lever/{item['id']}?mode=json",
            item,
        )

    store = FilesystemArtifactStore(tmp_path / "raw", snapshot_id_factory=lambda: "snap")
    pipeline = IngestionPipeline(
        http=http,
        store=store,
        clock=lambda: datetime(2026, 5, 14, 12, 0, tzinfo=timezone.utc),
        policy_factory=passthrough_policy,
    )

    result = pipeline.run_full(portal)
    assert result.discovered == 2
    assert result.scraped == 2
    assert result.partial == 0
    assert len(result.snapshots) == 2

    first = result.snapshots[0].result
    assert first.driver == "json_api"
    assert first.raw["company"] == "Lever"
    assert first.raw["title"].startswith("Senior")
    assert first.content_hash.startswith("sha256:")

    # Hash is stable across re-runs.
    second = pipeline.run_full(portal)
    assert second.snapshots[0].result.content_hash == first.content_hash
