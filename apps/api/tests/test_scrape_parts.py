import json

import pytest

from opencareerbazaar_ingestion import (
    map_part,
    PartSelectionError,
    PortalConfig,
    ScrapeListingJob,
    select_part,
)


def _json_portal() -> PortalConfig:
    return PortalConfig.model_validate(
        {
            "id": "ashby",
            "name": "Ashby",
            "base_url": "https://ashby.test",
            "default_driver": "json_api",
            "discovery": {
                "start_urls": ["/jobs"],
                "items_path": "jobs",
                "external_id_path": "id",
                "listing_url_path": "url",
            },
            "scraping": {
                "driver": "json_api",
                "input": "feed_split",
                "detail_select": {"items_path": "jobs", "id_path": "id"},
                "fields": {"title": "title", "company": {"literal": "Ashby"}},
            },
        }
    )


def _job(eid: str) -> ScrapeListingJob:
    return ScrapeListingJob(
        portal_id="ashby",
        listing_url="https://ashby.test/j/" + eid,
        canonical_url="https://ashby.test/j/" + eid,
        external_id=eid,
        driver="json_api",
        run_id="r1",
    )


def test_json_select_part_isolates_record():
    portal = _json_portal()
    feed = json.dumps({"jobs": [{"id": "a", "title": "A"}, {"id": "b", "title": "B"}]}).encode()
    part = select_part(portal, feed, "b")
    assert json.loads(part) == {"id": "b", "title": "B"}


def test_json_select_part_missing_raises():
    portal = _json_portal()
    feed = json.dumps({"jobs": [{"id": "a", "title": "A"}]}).encode()
    with pytest.raises(PartSelectionError):
        select_part(portal, feed, "zzz")


def test_json_map_part_builds_result_with_remote_source():
    portal = _json_portal()
    part = json.dumps({"id": "b", "title": "B"}).encode()
    result = map_part(portal, _job("b"), part)
    assert result.external_id == "b"
    assert result.raw["title"] == "B"
    assert result.raw["company"] == "Ashby"
    assert result.canonical_url == "https://ashby.test/j/b"  # remote URL, not spool key
    assert result.content_hash
