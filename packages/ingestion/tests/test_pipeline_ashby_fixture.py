"""Pipeline test against a recorded Ashby-shaped board response.

Ashby returns full posting content inside the board response, so the
``detail_select`` mechanism (rather than a per-posting URL) is exercised
here.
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
  - id: ashby-test
    name: Ashby test
    base_url: https://api.ashbyhq.com
    default_driver: json_api
    discovery:
      full:
        start_urls: ["/posting-api/job-board/ashby?includeCompensation=true"]
        items_path: "jobs"
        external_id_path: "id"
        listing_url_path: "jobUrl"
        posted_at_path: "publishedAt"
    scraping:
      driver: json_api
      detail_url_template: "/posting-api/job-board/ashby?includeCompensation=true"
      detail_select:
        items_path: "jobs"
        id_path: "id"
      fields:
        title: "title"
        company: { literal: "Ashby" }
        location: "location"
        department: "department"
        team: "team"
        employment_type: "employmentType"
        description_html: "descriptionHtml"
        description_plain: "descriptionPlain"
        apply_url: "applyUrl"
        posted_at: "publishedAt"
        compensation: "compensation.summary"
"""


def test_pipeline_runs_against_ashby_fixture(
    tmp_path: Path, load_fixture, passthrough_policy
) -> None:
    config_path = tmp_path / "p.yml"
    config_path.write_text(_PORTAL_YAML, encoding="utf-8")
    portal = load_portal_config(config_path, env={}).portals[0]

    board = load_fixture("ashby_board.json")
    http = FakeHttpClient()
    http.register_json(
        "https://api.ashbyhq.com/posting-api/job-board/ashby?includeCompensation=true",
        board,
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
    # Only ONE network call: the board fetch in discovery is reused by the scraper.
    assert len(http.calls) == 1

    snapshots = {s.result.external_id: s for s in result.snapshots}
    aaaa = snapshots["ash-aaaa"].result
    assert aaaa.raw["title"].startswith("Staff")
    assert aaaa.raw["compensation"] == "$210k-$260k"
    assert aaaa.raw["company"] == "Ashby"
    assert aaaa.content_hash.startswith("sha256:")
