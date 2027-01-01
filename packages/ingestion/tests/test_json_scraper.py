# pylint: disable=duplicate-code  # YAML portal fixtures intentionally repeat across tests
from datetime import datetime, timezone
from pathlib import Path

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.contracts import ScrapeListingJob
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse
from opencareerbazaar_ingestion.scrapers.json_api import JsonApiScraperDriver


def _portal_with_template(tmp_path: Path):
    text = """
version: 1
portals:
  - id: demo
    name: Demo
    base_url: https://api.example.com
    default_driver: json_api
    discovery:
      start_urls: ["/board"]
      external_id_path: "id"
      listing_url_path: "url"
    scraping:
      driver: json_api
      detail_url_template: "/board/{external_id}"
      fields:
        title: "text"
        company: { literal: "Demo Co" }
        missing: "does.not.exist"
"""
    path = tmp_path / "p.yml"
    path.write_text(text, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def _portal_with_select(tmp_path: Path):
    text = """
version: 1
portals:
  - id: demo
    name: Demo
    base_url: https://api.example.com
    default_driver: json_api
    discovery:
      start_urls: ["/board"]
      items_path: "jobs"
      external_id_path: "id"
      listing_url_path: "url"
    scraping:
      driver: json_api
      input: feed_split
      detail_select:
        items_path: "jobs"
        id_path: "id"
      fields:
        title: "title"
"""
    path = tmp_path / "p.yml"
    path.write_text(text, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


def test_scraper_fetches_detail_template(tmp_path) -> None:
    portal = _portal_with_template(tmp_path)
    http = FakeHttpClient()
    http.register_json(
        "https://api.example.com/board/abc",
        {"text": "Backend Engineer"},
    )
    driver = JsonApiScraperDriver(http, clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc))
    job = ScrapeListingJob(
        portal_id="demo",
        listing_url="https://example.com/jobs/abc",
        canonical_url="https://example.com/jobs/abc",
        external_id="abc",
        driver="json_api",
        run_id="run-1",
    )
    result = driver.scrape(job, portal)
    assert result.raw == {"title": "Backend Engineer", "company": "Demo Co", "missing": None}
    assert result.source_trace.partial is True  # because "missing" is None
    assert result.content_hash.startswith("sha256:")
    assert result.http.status_code == 200


def test_scraper_uses_detail_select_from_cache(tmp_path) -> None:
    portal = _portal_with_select(tmp_path)
    http = FakeHttpClient()
    http.register_json(
        "https://api.example.com/board",
        {"jobs": [{"id": "abc", "title": "Frontend Engineer"}]},
    )
    driver = JsonApiScraperDriver(http, clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc))
    job = ScrapeListingJob(
        portal_id="demo",
        listing_url="https://example.com/jobs/abc",
        canonical_url="https://example.com/jobs/abc",
        external_id="abc",
        driver="json_api",
        run_id="r",
    )
    result = driver.scrape(job, portal)
    assert result.raw == {"title": "Frontend Engineer"}
    # Only one network call (the implicit board fetch).
    assert len(http.calls) == 1


def test_scraper_uses_source_page_cache_for_paginated_detail_select(tmp_path) -> None:
    portal = _portal_with_select(tmp_path)
    http = FakeHttpClient()
    fetch_cache = {
        "https://api.example.com/board?page=1": HttpResponse(
            status_code=200,
            final_url="https://api.example.com/board?page=1",
            headers={},
            content=b'{"jobs":[{"id":"page-1","title":"Page 1 Engineer"}]}',
        ),
        "https://api.example.com/board?page=2": HttpResponse(
            status_code=200,
            final_url="https://api.example.com/board?page=2",
            headers={},
            content=b'{"jobs":[{"id":"page-2","title":"Page 2 Engineer"}]}',
        ),
    }
    driver = JsonApiScraperDriver(
        http,
        clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc),
        fetch_cache=fetch_cache,
    )
    job = ScrapeListingJob(
        portal_id="demo",
        listing_url="https://example.com/jobs/page-2",
        canonical_url="https://example.com/jobs/page-2",
        external_id="page-2",
        source_page_url="https://api.example.com/board?page=2",
        driver="json_api",
        run_id="r",
    )

    result = driver.scrape(job, portal)

    assert result.raw == {"title": "Page 2 Engineer"}
    assert http.calls == []


def test_scraper_raises_for_4xx(tmp_path) -> None:
    portal = _portal_with_template(tmp_path)
    http = FakeHttpClient()

    http.register(
        "https://api.example.com/board/abc",
        HttpResponse(
            status_code=404,
            final_url="https://api.example.com/board/abc",
            headers={},
            content=b"not found",
        ),
    )
    driver = JsonApiScraperDriver(http, clock=lambda: datetime(2026, 5, 14, tzinfo=timezone.utc))
    job = ScrapeListingJob(
        portal_id="demo",
        listing_url="https://example.com/jobs/abc",
        canonical_url="https://example.com/jobs/abc",
        external_id="abc",
        driver="json_api",
        run_id="r",
    )
    try:
        driver.scrape(job, portal)
    except RuntimeError as exc:
        assert "404" in str(exc)
    else:
        raise AssertionError("expected RuntimeError on 404")
