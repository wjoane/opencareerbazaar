"""Per-portal crawler safety policy: rate-limit pacing + robots.txt respect.

Documented contract:

* ``portal.rate_limit.requests_per_minute`` paces consecutive GETs for a
  portal so a single live run cannot hammer the source.
* ``CRAWLER_RESPECT_ROBOTS_TXT`` (env var, default ``true``) enables
  robots.txt parsing. Disallowed URLs raise :class:`RobotsDisallowed`
  instead of being fetched.

The policy is wrapped around an :class:`HttpClient` and presented to
discovery + scraper drivers as another :class:`HttpClient` — so the
existing call sites do not need to be aware of pacing or robots.txt.

robots.txt is fetched once per ``scheme://netloc`` and parsed with
``urllib.robotparser``. Missing or 4xx/5xx robots responses fail open
with a logged warning; failing closed would make the crawler brittle
against transient outages on the target site.
"""

from __future__ import annotations

from jobfitengine_shared.logging import get_logger
import os
import time
import urllib.robotparser
from typing import Callable, Mapping
from urllib.parse import urlsplit

from jobfitengine_ingestion.config import PortalConfig
from jobfitengine_ingestion.http import HttpClient, HttpResponse


class RobotsDisallowed(RuntimeError):
    """Raised when robots.txt forbids a URL for the configured User-Agent."""


def _env_bool(name: str, *, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class PolicyHttpClient:
    """``HttpClient`` wrapper that applies a portal's crawler policy.

    Each ``get()`` performs (in order):

    1. A robots.txt check (when ``respect_robots`` is true).
    2. A monotonic-clock throttle that paces requests to at most
       ``rate_limit.requests_per_minute``.

    Both checks are skipped for the policy's own robots.txt fetches —
    those go straight to the wrapped client.
    """

    def __init__(
        self,
        http: HttpClient,
        portal: PortalConfig,
        *,
        respect_robots: bool | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._portal_id = portal.id
        self._logger = get_logger("ingestion", portal.id)
        self._user_agent = portal.request.user_agent or "*"
        rpm = max(portal.rate_limit.requests_per_minute, 1)
        self._min_interval = 60.0 / rpm
        self._sleep = sleep
        self._monotonic = monotonic
        self._last_request_at: float | None = None
        if respect_robots is None:
            respect_robots = _env_bool("CRAWLER_RESPECT_ROBOTS_TXT", default=True)
        self._respect_robots = respect_robots
        # Maps "scheme://netloc" -> parser (or None when robots was missing).
        self._robots_cache: dict[str, urllib.robotparser.RobotFileParser | None] = {}

    def get(
        self,
        url: str,
        *,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        self.enforce(url)
        return self._http.get(url, headers=headers)

    def enforce(self, url: str) -> None:
        """Apply robots + rate-limit gating without performing a fetch.

        Browser-driven components (Playwright discovery and the
        Playwright scraper driver) issue their own ``page.goto()`` calls,
        bypassing :meth:`get`. They call ``enforce(url)`` before each
        navigation so that Playwright traffic respects the same
        ``rate_limit.requests_per_minute`` pacing and
        ``CRAWLER_RESPECT_ROBOTS_TXT`` contract as httpx fetches —
        otherwise the documented per-portal safety policy would silently
        drop on the browser path.
        """

        if not self.is_allowed(url):
            raise RobotsDisallowed(
                f"robots.txt for {urlsplit(url).netloc} disallows {url} "
                f"for User-Agent={self._user_agent!r}"
            )
        self._throttle()

    def is_allowed(self, url: str) -> bool:
        """Robots-only check without the rate-limit side effect.

        Browser route handlers need to gate the *actual* requests
        Playwright issues (top-frame navs and AJAX triggered after a
        click) but cannot use :meth:`enforce`, which would also pace
        the call and double-throttle against any pre-navigation
        ``enforce`` already done. ``is_allowed`` reuses the cached
        robots.txt parsing without touching the throttle clock, so
        either path is safe to call independently.

        Fails open when ``CRAWLER_RESPECT_ROBOTS_TXT`` is disabled or
        ``robots.txt`` was unavailable, mirroring the documented
        contract in this module's header.
        """

        if not self._respect_robots:
            return True
        return self._allowed_by_robots(url)

    def _throttle(self) -> None:
        now = self._monotonic()
        if self._last_request_at is not None:
            wait = self._min_interval - (now - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
                now = self._monotonic()
        self._last_request_at = now

    def _allowed_by_robots(self, url: str) -> bool:
        parts = urlsplit(url)
        if not parts.scheme or not parts.netloc:
            return True  # Relative or non-HTTP URLs: nothing to check.
        host = f"{parts.scheme}://{parts.netloc}"
        if host not in self._robots_cache:
            self._robots_cache[host] = self._load_robots(host)
        parser = self._robots_cache[host]
        if parser is None:
            return True  # robots.txt missing/errored -> fail open.
        return parser.can_fetch(self._user_agent, url)

    def _load_robots(self, host: str) -> urllib.robotparser.RobotFileParser | None:
        robots_url = host + "/robots.txt"
        try:
            # Direct call into the wrapped client: do NOT route through
            # our own get() (would self-recurse on robots) or throttle
            # (robots is a one-off bootstrap fetch, not a portal page).
            response = self._http.get(robots_url)
        except Exception as exc:
            self._logger.warn("robots.txt fetch failed", host=host, exc=exc)
            return None
        if response.status_code >= 400:
            return None
        parser = urllib.robotparser.RobotFileParser()
        try:
            parser.parse(response.text.splitlines())
        except Exception as exc:  # pragma: no cover - defensive
            self._logger.warn("robots.txt parse failed", host=host, exc=exc)
            return None
        return parser
