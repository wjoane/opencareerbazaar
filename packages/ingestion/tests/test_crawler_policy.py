"""Tests for the crawler safety policy: rate-limit pacing + robots.txt."""

from __future__ import annotations

import pytest

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.crawler_policy import (
    PolicyHttpClient,
    RobotsDisallowed,
)
from opencareerbazaar_ingestion.http import FakeHttpClient, HttpResponse

_PORTAL_YAML = """
version: 1
portals:
  - id: ratey
    name: Ratey
    base_url: https://board.example.com
    default_driver: html
    request:
      user_agent: "opencareerbazaar-bot/0.1"
    rate_limit:
      requests_per_minute: 60
      concurrency: 1
    discovery:
      start_urls: ["/jobs"]
      listing_links:
        selector: "a"
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title: { selector: "h1", value: text }
"""


def _portal(tmp_path, *, rpm: int = 60):
    text = _PORTAL_YAML.replace("requests_per_minute: 60", f"requests_per_minute: {rpm}")
    path = tmp_path / "p.yml"
    path.write_text(text, encoding="utf-8")
    return load_portal_config(path, env={}).portals[0]


class _Clock:
    """Deterministic monotonic clock + sleep recorder."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def test_rate_limit_paces_consecutive_gets(tmp_path) -> None:
    """At 60 rpm a portal must see >= 1s between requests.

    Without enforcement the live demo hammers portals back-to-back; this
    test pins the contract documented in
    ``config/portals-yml-reference.md`` (rate_limit section).
    """

    portal = _portal(tmp_path, rpm=60)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/a", HttpResponse(200, "https://board.example.com/a", {}, b"ok")
    )
    http.register(
        "https://board.example.com/b", HttpResponse(200, "https://board.example.com/b", {}, b"ok")
    )
    clock = _Clock()

    client = PolicyHttpClient(
        http,
        portal,
        respect_robots=False,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    client.get("https://board.example.com/a")
    # No time has passed in the fake clock yet -> the second GET should
    # be paced to the configured minimum interval (1s for 60rpm).
    client.get("https://board.example.com/b")

    assert clock.sleeps == [pytest.approx(1.0, rel=1e-3)]


def test_rate_limit_no_sleep_when_interval_already_elapsed(tmp_path) -> None:
    portal = _portal(tmp_path, rpm=60)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/a", HttpResponse(200, "https://board.example.com/a", {}, b"ok")
    )
    http.register(
        "https://board.example.com/b", HttpResponse(200, "https://board.example.com/b", {}, b"ok")
    )
    clock = _Clock()

    client = PolicyHttpClient(
        http,
        portal,
        respect_robots=False,
        monotonic=clock.monotonic,
        sleep=clock.sleep,
    )
    client.get("https://board.example.com/a")
    clock.now = 2.0  # simulate 2 seconds of unrelated work
    client.get("https://board.example.com/b")

    assert clock.sleeps == []


def test_robots_disallow_blocks_request(tmp_path) -> None:
    """A disallowed URL must raise before the wrapped client is called."""

    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/robots.txt",
        HttpResponse(
            200,
            "https://board.example.com/robots.txt",
            {"content-type": "text/plain"},
            b"User-agent: *\nDisallow: /private\n",
        ),
    )
    http.register(
        "https://board.example.com/public",
        HttpResponse(200, "https://board.example.com/public", {}, b"ok"),
    )

    client = PolicyHttpClient(http, portal, respect_robots=True)
    # /public is allowed.
    client.get("https://board.example.com/public")
    # /private is disallowed.
    with pytest.raises(RobotsDisallowed):
        client.get("https://board.example.com/private")


def test_robots_disabled_skips_check(tmp_path) -> None:
    """With CRAWLER_RESPECT_ROBOTS_TXT off no robots.txt fetch happens."""

    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/private",
        HttpResponse(200, "https://board.example.com/private", {}, b"ok"),
    )

    client = PolicyHttpClient(http, portal, respect_robots=False)
    client.get("https://board.example.com/private")

    fetched = [call[0] for call in http.calls]
    assert "https://board.example.com/robots.txt" not in fetched


def test_robots_fetch_failure_logs_under_portal_domain(tmp_path, log_records) -> None:
    """A robots.txt fetch failure must be logged into the portal's folder, not general.

    The portal id is known to ``PolicyHttpClient`` (stored at construction), so
    the fail-open warning belongs under ``ingestion/<portal_id>`` rather than
    ``ingestion/general``.
    """

    class _RobotsBoom:
        def get(self, url: str, *, headers=None) -> HttpResponse:
            if url.endswith("/robots.txt"):
                raise ConnectionError("boom")
            return HttpResponse(200, url, {}, b"ok")

    portal = _portal(tmp_path)  # id: ratey
    client = PolicyHttpClient(_RobotsBoom(), portal, respect_robots=True)
    client.get("https://board.example.com/private")  # triggers robots fetch + warn

    warnings = [r for r in log_records if r.message == "robots.txt fetch failed"]
    assert warnings, "expected a robots.txt fetch-failure warning"
    assert all(r.component == "ingestion" and r.domain == "ratey" for r in warnings)


def test_robots_unavailable_fails_open(tmp_path) -> None:
    """When robots.txt is missing/5xx the policy must allow fetches.

    Failing closed would make the crawler brittle against transient
    errors; the documented behaviour is fail-open with a warning.
    """

    portal = _portal(tmp_path)
    http = FakeHttpClient()
    http.register(
        "https://board.example.com/robots.txt",
        HttpResponse(404, "https://board.example.com/robots.txt", {}, b""),
    )
    http.register(
        "https://board.example.com/private",
        HttpResponse(200, "https://board.example.com/private", {}, b"ok"),
    )
    client = PolicyHttpClient(http, portal, respect_robots=True)
    client.get("https://board.example.com/private")  # must not raise
