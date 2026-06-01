"""Shared Playwright lifecycle + cross-origin auth-scope route handler.

Both the discovery-side ``PlaywrightListingPageBrowser`` and the
scraping-side ``PlaywrightPageFetcher`` need the same playwright
context plumbing: launch a chromium instance, configure
``extra_http_headers`` / ``user_agent`` / ``navigation_timeout``, install
a route handler that strips portal-scoped headers from cross-origin
requests and gates same-origin requests through ``is_allowed``, and
tear everything down on close. This module owns that logic so the two
entry points cannot drift.
"""

from __future__ import annotations

from jobfitengine_shared.logging import get_logger
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

__all__ = [
    "LaunchConfig",
    "PlaywrightClientBase",
    "close_handles",
    "install_auth_scope_route",
    "launch_context",
    "same_origin",
]

logger = get_logger("ingestion", "general")


def same_origin(target: str, allowed_origin: str) -> bool:
    """True iff ``target`` shares scheme+host+port with ``allowed_origin``."""

    a = urlsplit(target)
    b = urlsplit(allowed_origin)
    if not a.scheme or not a.netloc or not b.scheme or not b.netloc:
        return False
    return (a.scheme.lower(), a.netloc.lower()) == (b.scheme.lower(), b.netloc.lower())


@dataclass(frozen=True)
class LaunchConfig:
    """Playwright launch + context creation parameters."""

    user_agent: str | None = None
    headless: bool = True
    navigation_timeout_ms: int = 30_000


def launch_context(
    launch_cfg: LaunchConfig,
    extra_headers: dict[str, str],
) -> tuple[Any, Any, Any]:
    """Start playwright, launch chromium, and return ``(pw, browser, context)``.

    Raises ``RuntimeError`` with an actionable install hint when the
    optional playwright dependency is missing.
    """

    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - dep check
        raise RuntimeError(
            "playwright is not installed. Install with "
            "'pip install jobfitengine-ingestion[playwright] "
            "&& playwright install chromium'."
        ) from exc

    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=launch_cfg.headless)
    context = browser.new_context(
        user_agent=launch_cfg.user_agent,
        extra_http_headers=extra_headers or None,
    )
    context.set_default_navigation_timeout(launch_cfg.navigation_timeout_ms)
    return pw, browser, context


def install_auth_scope_route(
    context: Any,
    *,
    auth_origin: str | None,
    extra_headers: dict[str, str],
    is_allowed: Callable[[str], bool] | None,
) -> None:
    """Install the cross-origin header filter + robots gate on ``context``.

    No-op when neither portal-scoped headers nor a robots gate are
    wired (the helper has nothing to enforce). On every outgoing
    request the route handler:

    1. Strips all portal-configured headers from cross-origin requests
       (browser-added headers like User-Agent are preserved).
    2. Aborts same-origin document / XHR / fetch requests that
       ``is_allowed`` rejects.
    """

    if context is None:
        return
    if auth_origin is None and is_allowed is None:
        return
    if not extra_headers and is_allowed is None:
        return

    sensitive_lower = {k.lower() for k in extra_headers}

    def _handler(route: Any, request: Any) -> None:
        is_same_origin = (
            auth_origin is not None and same_origin(request.url, auth_origin)
        )
        if not is_same_origin and sensitive_lower:
            filtered = {
                k: v
                for k, v in request.headers.items()
                if k.lower() not in sensitive_lower
            }
            route.continue_(headers=filtered)
            return
        if (
            is_same_origin
            and is_allowed is not None
            and request.resource_type in ("document", "xhr", "fetch")
            and not is_allowed(request.url)
        ):
            route.abort("blockedbyclient")
            return
        route.continue_()

    context.route("**/*", _handler)


class PlaywrightClientBase:  # pylint: disable=too-few-public-methods
    """Shared lifecycle state for Playwright-backed clients.

    Both the discovery-side listing browser and the scraping-side page
    fetcher need the same configuration vocabulary (user agent, request
    headers, auth origin, robots gate) and the same lazily-initialised
    handles. Subclasses add only what is specific to their access
    pattern — e.g. the discovery browser keeps a long-lived ``_page``.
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
    ) -> None:
        self._launch_cfg = LaunchConfig(
            user_agent=user_agent,
            headless=headless,
            navigation_timeout_ms=navigation_timeout_ms,
        )
        self._extra_headers = dict(extra_headers or {})
        self._auth_origin = auth_origin
        self._enforce_url = enforce_url
        self._is_allowed = is_allowed
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None


def close_handles(
    *,
    page: Any = None,
    context: Any = None,
    browser: Any = None,
    playwright: Any = None,
) -> None:
    """Best-effort teardown of playwright handles; never raises."""

    try:
        if page is not None:
            page.close()
        if context is not None:
            context.close()
        if browser is not None:
            browser.close()
        if playwright is not None:
            playwright.stop()
    except Exception as exc:  # pragma: no cover - defensive
        logger.warn("playwright cleanup failed", exc=exc)
