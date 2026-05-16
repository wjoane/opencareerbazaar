"""PageFetcher protocol and Playwright implementation.

A ``PageFetcher`` returns the *rendered* HTML for a URL — after
JavaScript has run — wrapped in the same :class:`HttpResponse`
envelope as the httpx-based clients. That lets the rest of the
ingestion pipeline reason about Playwright-fetched pages exactly
like httpx-fetched ones.
"""

from __future__ import annotations

import logging
from typing import Protocol

from jobfitengine_ingestion.http import HttpResponse
from jobfitengine_ingestion.playwright_runtime import (
    PlaywrightClientBase,
    close_handles,
    install_auth_scope_route,
    launch_context,
)

logger = logging.getLogger(__name__)


class PageFetcher(Protocol):
    def fetch(
        self,
        url: str,
        *,
        wait_for_selector: str | None = None,
        wait_until: str = "networkidle",
    ) -> HttpResponse: ...

    def close(self) -> None: ...


class PlaywrightPageFetcher(PlaywrightClientBase):
    """Renders pages with a headless Chromium.

    A single browser + context is reused across calls. Closing the
    fetcher is mandatory in production code; the pipeline calls
    ``close()`` after each portal run.

    Crawler-safety wiring mirrors
    :class:`~jobfitengine_ingestion.discovery.listing_browser.PlaywrightListingPageBrowser`:
    ``auth_origin`` scopes portal-configured headers to same-origin
    traffic (case-insensitive); ``enforce_url`` pre-gates each
    navigation with robots + rate-limit; ``is_allowed`` lets the route
    handler abort any robots-disallowed secondary fetch / XHR the
    rendered page issues after navigate().
    """

    def _ensure_browser(self) -> None:
        if self._context is not None:
            return
        self._playwright, self._browser, self._context = launch_context(
            self._launch_cfg, self._extra_headers
        )
        install_auth_scope_route(
            self._context,
            auth_origin=self._auth_origin,
            extra_headers=self._extra_headers,
            is_allowed=self._is_allowed,
        )

    def fetch(
        self,
        url: str,
        *,
        wait_for_selector: str | None = None,
        wait_until: str = "networkidle",
    ) -> HttpResponse:
        """Render ``url`` and return the response envelope.

        Applies ``enforce_url`` before opening the page so a robots
        disallow never produces a browser fetch.
        """

        if self._enforce_url is not None:
            self._enforce_url(url)
        self._ensure_browser()
        assert self._context is not None
        page = self._context.new_page()
        try:
            response = page.goto(url, wait_until=wait_until)
            if wait_for_selector:
                page.wait_for_selector(
                    wait_for_selector, timeout=self._launch_cfg.navigation_timeout_ms
                )
            content = page.content()
            status_code = response.status if response is not None else 200
            final_url = page.url
            headers: dict[str, str] = dict(response.headers) if response is not None else {}
            return HttpResponse(
                status_code=status_code,
                final_url=final_url,
                headers=headers,
                content=content.encode("utf-8"),
            )
        finally:
            page.close()

    def close(self) -> None:
        close_handles(
            context=self._context,
            browser=self._browser,
            playwright=self._playwright,
        )
        self._context = None
        self._browser = None
        self._playwright = None
