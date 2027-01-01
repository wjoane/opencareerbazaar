"""Stateful Playwright browser used for click-based discovery pagination.

Unlike :class:`PlaywrightPageFetcher`, which opens a fresh page per call,
``ListingPageBrowser`` keeps the same page alive across navigations and
clicks so that JS-driven pagination (where clicking a button mutates the
listing in place) can be driven from the discovery service.

The protocol is small on purpose so tests can drop in a fake.
"""

from __future__ import annotations

from typing import Any, Callable, Protocol

from opencareerbazaar_ingestion.http import HttpResponse
from opencareerbazaar_ingestion.playwright_runtime import (
    PlaywrightClientBase,
    close_handles,
    install_auth_scope_route,
    launch_context,
)
from opencareerbazaar_shared.logging import get_logger


class ListingPageBrowser(Protocol):
    def navigate(
        self,
        url: str,
        *,
        wait_for_selector: str | None = None,
        wait_until: str = "domcontentloaded",
        timeout_ms: int = 30_000,
    ) -> HttpResponse: ...

    def content(self) -> HttpResponse: ...

    def click_next(
        self,
        selector: str,
        *,
        wait_for_selector: str | None = None,
        timeout_ms: int = 30_000,
    ) -> bool:
        """Click an element matched by ``selector`` to advance to the next page.

        Returns ``True`` if the click happened (advancing pagination),
        ``False`` if no eligible element exists or the element is disabled.
        """

    def close(self) -> None: ...


class PlaywrightListingPageBrowser(PlaywrightClientBase):
    """Playwright-backed implementation of :class:`ListingPageBrowser`.

    A single tab is held for the whole discovery run; per-portal cleanup
    happens via ``close()``. Navigation is synchronous; the surrounding
    discovery loop is also synchronous (it just sleeps inside the
    browser process while pages load).

    Crawler safety on the browser path:

    * ``auth_origin`` scopes every portal-configured header to the
      portal's own origin (case-insensitive match against the configured
      header names). Without it Playwright's ``extra_http_headers``
      would leak bearer tokens and other secret-bearing headers onto
      third-party subresources (analytics, CDN images).
    * ``enforce_url`` runs the crawler policy (robots.txt +
      ``rate_limit.requests_per_minute``) before every ``page.goto``.
    * ``is_allowed`` is the throttle-free robots check used by the
      context route handler to abort click-triggered document / XHR /
      fetch requests whose target URL is only resolved by Playwright
      after the click and so cannot be pre-checked by ``enforce_url``.
    """

    def __init__(
        self,
        *,
        user_agent: str | None = None,
        extra_headers: dict[str, str] | None = None,
        navigation_timeout_ms: int = 30_000,
        headless: bool = True,
        auth_origin: str | None = None,
        enforce_url: Callable[[str], None] | None = None,
        is_allowed: Callable[[str], bool] | None = None,
        portal_id: str | None = None,
    ) -> None:
        super().__init__(
            user_agent=user_agent,
            extra_headers=extra_headers,
            navigation_timeout_ms=navigation_timeout_ms,
            headless=headless,
            auth_origin=auth_origin,
            enforce_url=enforce_url,
            is_allowed=is_allowed,
        )
        self._page: Any = None
        self._log = get_logger("ingestion", portal_id or "general")

    def _ensure_page(self) -> None:
        if self._page is not None:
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
        self._page = self._context.new_page()

    def navigate(
        self,
        url: str,
        *,
        wait_for_selector: str | None = None,
        wait_until: str = "domcontentloaded",
        timeout_ms: int = 30_000,
    ) -> HttpResponse:
        """Open ``url`` in the held tab and return a synthetic HttpResponse.

        Applies ``enforce_url`` before spawning Playwright so a robots
        disallow never produces a browser fetch.
        """

        if self._enforce_url is not None:
            self._enforce_url(url)
        self._ensure_page()
        assert self._page is not None
        response = self._page.goto(url, wait_until=wait_until, timeout=timeout_ms)
        if wait_for_selector:
            self._page.wait_for_selector(wait_for_selector, timeout=timeout_ms)
        return self._response(
            status_code=response.status if response is not None else 200,
            response_headers=dict(response.headers) if response is not None else {},
        )

    def content(self) -> HttpResponse:
        assert self._page is not None
        return self._response(status_code=200, response_headers={})

    def click_next(
        self,
        selector: str,
        *,
        wait_for_selector: str | None = None,
        timeout_ms: int = 30_000,
    ) -> bool:
        """Click ``selector`` and wait for pagination to settle.

        Handles both navigation-style pagination (URL changes; e.g.
        Angular SPAs that update history.pushState) and AJAX-append
        pagination (URL stays the same; new listings are appended to
        the existing DOM — typical for "load more" buttons).

        Pagination is considered "settled" when ONE of:

        1. The page URL changes within 2s of the click — followed by an
           optional ``wait_for_selector`` wait.
        2. The URL doesn't change but the count of elements matching
           ``wait_for_selector`` grows above its pre-click value within
           ``timeout_ms``.
        3. Neither happens but ``networkidle`` settles within 5s
           (fallback that handles non-listing JS interactions).

        Returns ``False`` when the button is missing/disabled, or when
        the click produced no visible effect (treated as "exhausted").

        The rate-limit budget is consumed via ``enforce_url`` against
        the *current* page URL (the click's target URL is robots-gated
        by the context route handler) — that avoids double-throttling
        the ``page.goto`` issued by :meth:`navigate`.
        """

        assert self._page is not None
        if self._enforce_url is not None:
            self._enforce_url(self._page.url)
        button = self._page.query_selector(selector)
        if button is None or button.is_disabled():
            self._log.debug(
                "next button missing or disabled; pagination exhausted",
                selector=selector,
                url=self._page.url,
            )
            return False

        try:
            button.scroll_into_view_if_needed(timeout=2_000)
        except Exception as err:  # noqa: BLE001
            self._log.debug("scroll into view failed; clicking anyway", exc=err)

        previous_url = self._page.url
        pre_count: int | None = None
        if wait_for_selector is not None:
            pre_count = len(self._page.query_selector_all(wait_for_selector))

        button.click()

        try:
            self._page.wait_for_function(
                "(prev) => location.href !== prev",
                arg=previous_url,
                timeout=2_000,
            )
            url_changed = True
        except Exception:  # noqa: BLE001 - expected for AJAX-append pagination
            url_changed = False
            self._log.trace("url unchanged after click; assuming ajax pagination", url=previous_url)

        if url_changed:
            if wait_for_selector:
                self._page.wait_for_selector(wait_for_selector, timeout=timeout_ms)
            return True

        if wait_for_selector is not None and pre_count is not None:
            try:
                self._page.wait_for_function(
                    "({sel, min}) => document.querySelectorAll(sel).length > min",
                    arg={"sel": wait_for_selector, "min": pre_count},
                    timeout=timeout_ms,
                )
                return True
            except Exception as err:  # noqa: BLE001
                self._log.debug(
                    "no new listings after click; treating pagination as exhausted",
                    selector=wait_for_selector,
                    listing_count=pre_count,
                    url=self._page.url,
                    exc=err,
                )
                return False

        try:
            self._page.wait_for_load_state("networkidle", timeout=5_000)
        except Exception as err:  # noqa: BLE001
            self._log.debug("networkidle wait timed out after click", exc=err)
        return True

    def close(self) -> None:
        close_handles(
            page=self._page,
            context=self._context,
            browser=self._browser,
            playwright=self._playwright,
        )
        self._page = None
        self._context = None
        self._browser = None
        self._playwright = None

    def _response(self, *, status_code: int, response_headers: dict[str, str]) -> HttpResponse:
        assert self._page is not None
        html = self._page.content()
        return HttpResponse(
            status_code=status_code,
            final_url=self._page.url,
            headers=response_headers,
            content=html.encode("utf-8"),
        )
