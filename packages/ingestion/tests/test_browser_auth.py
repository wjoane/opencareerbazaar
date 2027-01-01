# pylint: disable=duplicate-code  # YAML portal fixtures intentionally repeat across tests
"""Bearer-auth propagation into Playwright-backed components.

The httpx scraper paths derive an ``Authorization: Bearer <token>``
header from ``portal.request.auth`` (``BaseScraperDriver._headers`` and
``DiscoveryService._request_headers``). The Playwright paths must do
the same — otherwise authenticated JS-rendered portals fail despite
the config contract.

This module also pins two safety guarantees added to keep the Playwright
path consistent with the documented crawler policy:

1. ``auth_origin`` bounds the bearer token to the portal's own origin so
   third-party subresources (analytics, CDNs) never see the credential.
2. ``enforce_url`` plumbs the :class:`PolicyHttpClient` rate-limit +
   robots.txt gate into Playwright's pre-``goto`` flow.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from opencareerbazaar_ingestion.config import load_portal_config
from opencareerbazaar_ingestion.crawler_policy import PolicyHttpClient
from opencareerbazaar_ingestion.discovery.service import DiscoveryService
from opencareerbazaar_ingestion.http import FakeHttpClient
from opencareerbazaar_ingestion.playwright_runtime import install_auth_scope_route
from opencareerbazaar_ingestion.scrapers.playwright_driver import PlaywrightScraperDriver

_AUTH_BROWSER_PORTAL_YAML = """
version: 1
portals:
  - id: pw-board
    name: PW Board
    base_url: https://spa.example.com
    default_driver: playwright
    request:
      user_agent: "test-ua"
      headers:
        X-Tenant: acme
      auth:
        type: bearer_env
        token_env: ACME_TOKEN
    discovery:
      start_urls: ["/jobs"]
      listing_links:
        selector: "a.card"
      browser:
        wait_for_selector: "a.card"
        wait_until: domcontentloaded
    scraping:
      driver: html
      detail_url_template: "/jobs/{external_id}"
      fields:
        title: { selector: "h1", value: text }
"""


def test_listing_browser_factory_propagates_bearer_auth(tmp_path, monkeypatch) -> None:
    path = tmp_path / "p.yml"
    path.write_text(_AUTH_BROWSER_PORTAL_YAML, encoding="utf-8")
    monkeypatch.setenv("ACME_TOKEN", "tok-xyz")
    portal = load_portal_config(path, env={"ACME_TOKEN": "tok-xyz"}).portals[0]

    service = DiscoveryService(FakeHttpClient())
    browser = service._build_listing_browser(portal)
    try:
        assert browser._extra_headers.get("Authorization") == "Bearer tok-xyz"
        assert browser._extra_headers.get("X-Tenant") == "acme"
    finally:
        browser.close()


def test_listing_browser_factory_scopes_auth_to_portal_origin(
    tmp_path, monkeypatch
) -> None:
    """The browser must know which origin can legitimately see Authorization.

    Without an ``auth_origin``, the Playwright context's
    ``extra_http_headers`` attaches the bearer to every outgoing request
    — including analytics beacons and third-party CDNs. The route
    handler installed at context-creation time strips Authorization for
    anything that isn't the portal's own origin; this test pins the
    plumbing from config -> browser.
    """

    path = tmp_path / "p.yml"
    path.write_text(_AUTH_BROWSER_PORTAL_YAML, encoding="utf-8")
    monkeypatch.setenv("ACME_TOKEN", "tok-xyz")
    portal = load_portal_config(path, env={"ACME_TOKEN": "tok-xyz"}).portals[0]

    service = DiscoveryService(FakeHttpClient())
    browser = service._build_listing_browser(portal)
    try:
        assert browser._auth_origin == "https://spa.example.com"
    finally:
        browser.close()


def test_listing_browser_factory_routes_through_crawler_policy(
    tmp_path, monkeypatch
) -> None:
    """Browser navigations must consult the same policy that guards httpx GETs.

    ``DiscoveryService._build_listing_browser`` reads the policy off the
    HTTP client it was constructed with. When that client is a
    :class:`PolicyHttpClient`, the browser receives its ``enforce``
    callable and runs the robots.txt + rate-limit check before each
    ``page.goto`` — closing the gap the original review called out.
    """

    path = tmp_path / "p.yml"
    path.write_text(_AUTH_BROWSER_PORTAL_YAML, encoding="utf-8")
    monkeypatch.setenv("ACME_TOKEN", "tok-xyz")
    portal = load_portal_config(path, env={"ACME_TOKEN": "tok-xyz"}).portals[0]

    policy_http = PolicyHttpClient(FakeHttpClient(), portal, respect_robots=False)
    service = DiscoveryService(policy_http)
    browser = service._build_listing_browser(portal)
    try:
        # The browser holds a bound method, not just *some* callable.
        assert browser._enforce_url == policy_http.enforce
    finally:
        browser.close()


def test_playwright_scraper_fetcher_scopes_auth_and_uses_policy(
    tmp_path, monkeypatch
) -> None:
    """Same wiring contract for the per-listing Playwright scraper driver."""

    path = tmp_path / "p.yml"
    path.write_text(_AUTH_BROWSER_PORTAL_YAML, encoding="utf-8")
    monkeypatch.setenv("ACME_TOKEN", "tok-xyz")
    portal = load_portal_config(path, env={"ACME_TOKEN": "tok-xyz"}).portals[0]

    policy_http = PolicyHttpClient(FakeHttpClient(), portal, respect_robots=False)
    driver = PlaywrightScraperDriver(policy_http)
    fetcher = driver._ensure_fetcher(portal)
    try:
        assert fetcher._extra_headers.get("Authorization") == "Bearer tok-xyz"
        assert fetcher._auth_origin == "https://spa.example.com"
        assert fetcher._enforce_url == policy_http.enforce
    finally:
        driver.close()


class _StubRoute:
    """Records what the route handler decided for a single request."""

    def __init__(self) -> None:
        self.continued: list[dict[str, str] | None] = []
        self.aborted: list[str | None] = []

    def continue_(self, *, headers: dict[str, str] | None = None) -> None:
        self.continued.append(headers)

    def abort(self, reason: str | None = None) -> None:
        self.aborted.append(reason)


@dataclass
class _StubRequest:
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    resource_type: str = "document"


class _StubContext:
    """Captures the handler registered via ``context.route(pattern, handler)``."""

    def __init__(self) -> None:
        self.handler = None  # type: ignore[var-annotated]

    def route(self, pattern: str, handler) -> None:  # noqa: ARG002
        self.handler = handler


def test_listing_browser_route_strips_all_portal_headers_case_insensitively() -> None:
    """Cross-origin requests must lose *every* portal-configured header.

    Earlier iterations only stripped an exact-case ``Authorization``.
    HTTP header names are case-insensitive (RFC 7230 §3.2) and an HTTP/2
    upgrade lowercases names on the wire; portals also legitimately use
    other secret-carrying headers like ``X-API-Key``. The handler now
    works against a lowercase set of every header name in
    ``extra_headers`` and applies to every cross-origin request,
    regardless of resource type.
    """

    stub_ctx = _StubContext()
    install_auth_scope_route(
        stub_ctx,
        auth_origin="https://portal.example.com",
        extra_headers={
            "X-API-Key": "secret-key",
            "X-Tenant": "acme",
            "authorization": "Bearer tok",  # deliberately lowercase
        },
        is_allowed=None,
    )
    assert stub_ctx.handler is not None

    # Cross-origin request carries all three sensitive headers — even
    # the lowercase variant the HTTP/2 transport emitted.
    route = _StubRoute()
    request = _StubRequest(
        "https://cdn.thirdparty.com/img.png",
        headers={
            "x-api-key": "secret-key",
            "X-Tenant": "acme",
            "authorization": "Bearer tok",
            "Accept": "image/*",
        },
        resource_type="image",
    )
    stub_ctx.handler(route, request)

    assert route.aborted == []
    assert len(route.continued) == 1
    forwarded = route.continued[0]
    assert forwarded is not None
    forwarded_lower = {k.lower() for k in forwarded}
    # Every configured header is gone, including the lowercase one.
    assert "x-api-key" not in forwarded_lower
    assert "x-tenant" not in forwarded_lower
    assert "authorization" not in forwarded_lower
    # Browser-default headers survive.
    assert forwarded.get("Accept") == "image/*"


def test_listing_browser_route_aborts_robots_disallowed_same_origin() -> None:
    """Same-origin document / XHR requests robots disallows must be aborted.

    ``click_button`` pagination resolves its target URL only after the
    click, so ``enforce_url`` cannot pre-check it. The route handler
    consults ``is_allowed`` instead and aborts the actual Playwright
    request — closing the gap left by the pre-call hook.
    """

    decisions: dict[str, bool] = {
        "https://portal.example.com/jobs/private": False,
        "https://portal.example.com/jobs/public": True,
    }
    stub_ctx = _StubContext()
    install_auth_scope_route(
        stub_ctx,
        auth_origin="https://portal.example.com",
        extra_headers={"X-Tenant": "acme"},
        is_allowed=lambda url: decisions.get(url, True),
    )
    assert stub_ctx.handler is not None

    # Disallowed same-origin document → abort.
    bad_route = _StubRoute()
    stub_ctx.handler(
        bad_route,
        _StubRequest(
            "https://portal.example.com/jobs/private",
            resource_type="document",
        ),
    )
    assert bad_route.aborted == ["blockedbyclient"]
    assert bad_route.continued == []

    # Allowed same-origin XHR → continue.
    good_route = _StubRoute()
    stub_ctx.handler(
        good_route,
        _StubRequest(
            "https://portal.example.com/jobs/public",
            resource_type="xhr",
        ),
    )
    assert good_route.aborted == []
    assert good_route.continued == [None]


def test_listing_browser_route_skips_robots_for_subresources() -> None:
    """Images / CSS / JS bypass the robots gate to avoid pathological cost.

    The rate limit applies per-page, not per-subresource; checking
    robots on every embedded asset would slow page loads without any
    matching policy benefit (those URLs share the document's origin
    and the document itself was already gated).
    """

    calls: list[str] = []

    def _record(url: str) -> bool:
        calls.append(url)
        return False  # would otherwise abort

    stub_ctx = _StubContext()
    install_auth_scope_route(
        stub_ctx,
        auth_origin="https://portal.example.com",
        extra_headers={},
        is_allowed=_record,
    )
    assert stub_ctx.handler is not None

    route = _StubRoute()
    stub_ctx.handler(
        route,
        _StubRequest(
            "https://portal.example.com/static/logo.svg",
            resource_type="image",
        ),
    )
    assert calls == []  # is_allowed never consulted for images
    assert route.continued == [None]
    assert route.aborted == []


def test_listing_browser_click_next_invokes_policy_before_click() -> None:
    """``click_next`` must consult the crawler policy before button.click().

    ``click_button`` pagination triggers either a navigation or an AJAX
    request, and both consume the portal's rate-limit budget. Without a
    pre-click ``enforce_url`` call the documented pacing falls away on
    the browser path even though ``navigate()`` honours it. The test
    stubs ``_page`` so the production code path runs without booting
    Playwright; we only need the policy hook ordering to fire.
    """

    from opencareerbazaar_ingestion.discovery.listing_browser import (
        PlaywrightListingPageBrowser,
    )

    enforce_calls: list[str] = []

    class _StubPage:
        url = "https://spa.example.com/board?page=1"

        def query_selector(self, selector: str):  # noqa: ARG002
            # Reporting "no button" exits click_next() quickly so the
            # test never has to fake button.click() / wait_for_function.
            return None

    browser = PlaywrightListingPageBrowser(
        enforce_url=enforce_calls.append,
    )
    browser._page = _StubPage()
    try:
        result = browser.click_next("button.next")
    finally:
        # Avoid the real Playwright cleanup path; we never booted it.
        browser._page = None
    assert result is False
    assert enforce_calls == ["https://spa.example.com/board?page=1"]
