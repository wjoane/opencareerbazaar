"""Discovery service: full and incremental scans over a portal's JSON board.

Pagination strategies for HTML / page-param sources are documented in
``packages/ingestion/src/opencareerbazaar_ingestion/discovery/pagination.py``
but are not exercised in this iteration; Lever and Ashby both return the
full board in a single response.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from urllib.parse import urljoin, urlsplit

from opencareerbazaar_ingestion.config import BrowserConfig, DiscoveryStage, PortalConfig
from opencareerbazaar_ingestion.contracts import DiscoveredListing
from opencareerbazaar_ingestion.discovery.listing_browser import ListingPageBrowser
from opencareerbazaar_ingestion.discovery.pagination import build_strategy
from opencareerbazaar_ingestion.dom_values import read_element_value
from opencareerbazaar_ingestion.http import HttpClient, HttpResponse
from opencareerbazaar_ingestion.request_headers import build_request_headers
from opencareerbazaar_shared.logging import get_logger
from opencareerbazaar_shared.mapping import extract
from opencareerbazaar_shared.urls import canonicalize_url


@dataclass
class DiscoveryRun:
    portal_id: str
    mode: str  # "full" | "incremental"
    run_id: str
    started_at: datetime
    listings: list[DiscoveredListing]
    fetched_urls: list[str]


# Fired once per absorbed page (including pages that yield no new
# listings). The second argument is the resume-cursor payload
# (start_url_index / next_url / page_index) plus a "page" descriptor
# ({"index", "url"}) describing the page just walked; consumers that
# persist the cursor should strip "page" first.
OnPageCallback = Callable[[list[DiscoveredListing], dict[str, Any]], None]


class DiscoveryFetchError(RuntimeError):
    """Raised when a source answered none of a run's start URLs successfully."""


def _pagination_strategy(stage: DiscoveryStage) -> Any | None:
    if stage.pagination is None:
        return None
    return build_strategy(stage.pagination)


def _max_pages(stage: DiscoveryStage, mode: str) -> int | None:
    """Page cap for this run, or ``None`` for unbounded.

    Full runs always paginate until a page yields no new listings, so
    ``pagination.max_pages`` only applies to incremental runs.
    """

    if stage.pagination is None:
        return 1
    if mode == "full":
        return None
    return stage.pagination.max_pages


def _listing_cap_reached(
    stage: DiscoveryStage, mode: str, listings: list[DiscoveredListing]
) -> bool:
    """Whether an incremental run has emitted its configured maximum."""
    return (
        mode == "incremental"
        and stage.max_listings is not None
        and len(listings) >= stage.max_listings
    )


@dataclass
class _RunState:
    """Per-run mutable state threaded through the per-start_url page walk."""

    mode: str
    run_id: str
    seen_external_ids: set[str] | None
    listings: list[DiscoveredListing] = field(default_factory=list)
    fetched_urls: list[str] = field(default_factory=list)
    emitted_external_ids: set[str] = field(default_factory=set)
    pages_loaded: int = 0
    first_fetch_error: str | None = None

    def raise_if_unreachable(self) -> None:
        """Fail a run that loaded no page, so it is not mistaken for an empty source."""
        if self.pages_loaded == 0 and self.first_fetch_error is not None:
            raise DiscoveryFetchError(self.first_fetch_error)

    def record_fetch_error(self, response: HttpResponse, url: str) -> None:
        if self.first_fetch_error is None:
            self.first_fetch_error = f"HTTP {response.status_code} from {url}"


@dataclass(frozen=True, slots=True)
class _StartUrlWalk:
    """Everything one start_url pagination walk needs, shared by the HTTP
    and browser paginators: which page sequence to walk (portal + stage +
    start_url), where it sits in the run (index, page cap), and where
    results land (state, on_page)."""

    portal: PortalConfig
    stage: DiscoveryStage
    start_url: str
    start_url_index: int
    max_pages: int | None
    state: _RunState
    on_page: OnPageCallback | None


def _now_utc() -> datetime:
    return datetime.now(tz=timezone.utc)


class DiscoveryService:
    """Runs a portal's discovery stage against its configured JSON board."""

    def __init__(
        self,
        http: HttpClient,
        *,
        clock: Callable[[], datetime] = _now_utc,
        run_id_factory: Callable[[], str] = lambda: str(uuid.uuid4()),
        fetch_cache: dict[str, HttpResponse] | None = None,
        listing_browser_factory: Callable[[PortalConfig], ListingPageBrowser] | None = None,
    ) -> None:
        self._http = http
        self._clock = clock
        self._run_id_factory = run_id_factory
        # Shared with the pipeline so a board fetch in discovery can be
        # reused by the scraper when detail_select is configured.
        self.fetch_cache: dict[str, HttpResponse] = fetch_cache if fetch_cache is not None else {}
        self._listing_browser_factory = listing_browser_factory

    def run_full(
        self,
        portal: PortalConfig,
        *,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        return self._run(
            portal,
            portal.discovery,
            mode="full",
            seen_external_ids=None,
            on_page=on_page,
            resume_state=resume_state,
        )

    def run_incremental(
        self,
        portal: PortalConfig,
        *,
        seen_external_ids: set[str] | None = None,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        return self._run(
            portal,
            portal.discovery,
            mode="incremental",
            seen_external_ids=seen_external_ids or set(),
            on_page=on_page,
            resume_state=resume_state,
        )

    def _request_headers(self, portal: PortalConfig) -> dict[str, str]:
        return build_request_headers(portal)

    def _run(
        self,
        portal: PortalConfig,
        stage: DiscoveryStage,
        *,
        mode: str,
        seen_external_ids: set[str] | None,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        run_id = self._run_id_factory()
        started_at = self._clock()
        get_logger("ingestion", portal.id).debug(
            "discovery run started",
            portal_id=portal.id,
            mode=mode,
            run_id=run_id,
        )
        if stage.requires_browser:
            return self._run_browser(
                portal,
                stage,
                mode=mode,
                seen_external_ids=seen_external_ids,
                run_id=run_id,
                started_at=started_at,
                on_page=on_page,
                resume_state=resume_state,
            )
        return self._run_http(
            portal,
            stage,
            mode=mode,
            seen_external_ids=seen_external_ids,
            run_id=run_id,
            started_at=started_at,
            on_page=on_page,
            resume_state=resume_state,
        )

    def _run_http(
        self,
        portal: PortalConfig,
        stage: DiscoveryStage,
        *,
        mode: str,
        seen_external_ids: set[str] | None,
        run_id: str,
        started_at: datetime,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        state = _RunState(mode=mode, run_id=run_id, seen_external_ids=seen_external_ids)
        strategy = _pagination_strategy(stage)
        max_pages = _max_pages(stage, mode)
        log = get_logger("ingestion", portal.id)

        resume_start_index = resume_state.get("start_url_index", 0) if resume_state else 0
        resume_next_url = resume_state.get("next_url") if resume_state else None
        resume_page_index = resume_state.get("page_index", 0) if resume_state else 0

        for index, start_url in enumerate(stage.start_urls):
            if index < resume_start_index:
                continue
            next_url_for_this = resume_next_url if index == resume_start_index else None
            page_index_for_this = resume_page_index if index == resume_start_index else 0
            if self._walk_start_url(
                _StartUrlWalk(
                    portal=portal,
                    stage=stage,
                    start_url=start_url,
                    start_url_index=index,
                    max_pages=max_pages,
                    state=state,
                    on_page=on_page,
                ),
                strategy=strategy,
                log=log,
                resume_next_url=next_url_for_this,
                resume_page_index=page_index_for_this,
            ):
                break

        if resume_state is None:
            state.raise_if_unreachable()
        log.info(
            "discovery run complete",
            portal_id=portal.id,
            mode=mode,
            listings=len(state.listings),
            pages=len(state.fetched_urls),
        )
        return DiscoveryRun(
            portal_id=portal.id,
            mode=mode,
            run_id=run_id,
            started_at=started_at,
            listings=state.listings,
            fetched_urls=state.fetched_urls,
        )

    def _walk_start_url(
        self,
        walk: _StartUrlWalk,
        *,
        strategy: Any | None,
        log: Any,
        resume_next_url: str | None,
        resume_page_index: int,
    ) -> bool:
        """Paginate one ``start_url``. Returns ``True`` if the run should stop entirely."""

        portal, stage, state = walk.portal, walk.stage, walk.state
        absolute_start = urljoin(portal.base_url + "/", walk.start_url.lstrip("/"))
        current_url = resume_next_url or absolute_start
        # page_index is only meaningful paired with resume_next_url — if
        # there's no next_url to resume to, this start_url begins fresh at
        # absolute_start regardless of any stale page_index value.
        page_index = resume_page_index if resume_next_url else 0

        while True:
            if walk.max_pages is not None and page_index >= walk.max_pages:
                return False
            state.fetched_urls.append(current_url)
            if current_url in self.fetch_cache:
                response = self.fetch_cache[current_url]
            else:
                response = self._http.get(current_url, headers=self._request_headers(portal))
                self.fetch_cache[current_url] = response

            if response.status_code >= 400:
                log.warn(
                    "page fetch failed",
                    portal_id=portal.id,
                    url=current_url,
                    status_code=response.status_code,
                )
                state.record_fetch_error(response, current_url)
                return False
            state.pages_loaded += 1

            new_count, stop = self._absorb_listings(
                items_seq=self._iter_listings(portal, stage, response, current_url, state.run_id),
                listings=state.listings,
                emitted=state.emitted_external_ids,
                stage=stage,
                mode=state.mode,
                seen=state.seen_external_ids,
            )
            log.debug("page fetched", portal_id=portal.id, url=current_url, new_count=new_count)

            if strategy is None or new_count == 0 or stop:
                next_url = None
            else:
                next_url = strategy.next_url(
                    start_url=absolute_start,
                    current_url=current_url,
                    response=response,
                    page_index=page_index,
                )
                if next_url == current_url:
                    next_url = None

            if walk.on_page is not None:
                new_listings = state.listings[-new_count:] if new_count else []
                walk.on_page(
                    new_listings,
                    {
                        "start_url_index": walk.start_url_index,
                        "next_url": next_url,
                        "page_index": page_index + 1,
                        "page": {"index": page_index, "url": current_url},
                    },
                )

            if stop:
                return _listing_cap_reached(stage, state.mode, state.listings)
            if next_url is None:
                return False
            current_url = next_url
            page_index += 1

    def _iter_listings(
        self,
        portal: PortalConfig,
        stage: DiscoveryStage,
        response: HttpResponse,
        current_url: str,
        run_id: str,
    ) -> Iterable[DiscoveredListing]:
        """Dispatch listing extraction to the mode-specific parser."""

        if stage.mode == "json":
            return self._iter_json_listings(portal, stage, response, current_url, run_id)
        if stage.mode == "rss":
            return self._iter_rss_listings(portal, stage, response, current_url, run_id)
        return self._iter_html_listings(portal, stage, response, current_url, run_id)

    def _run_browser(
        self,
        portal: PortalConfig,
        stage: DiscoveryStage,
        *,
        mode: str,
        seen_external_ids: set[str] | None,
        run_id: str,
        started_at: datetime,
        on_page: OnPageCallback | None = None,
        resume_state: dict[str, Any] | None = None,
    ) -> DiscoveryRun:
        """Browser-driven discovery for JS-rendered listing pages."""

        log = get_logger("ingestion", portal.id)
        browser_cfg = stage.browser
        assert browser_cfg is not None  # guaranteed by requires_browser branch
        browser = self._build_listing_browser(portal)
        max_pages = _max_pages(stage, mode)
        state = _RunState(mode=mode, run_id=run_id, seen_external_ids=seen_external_ids)

        resume_start_index = resume_state.get("start_url_index", 0) if resume_state else 0
        resume_page_index = resume_state.get("page_index", 0) if resume_state else 0

        try:
            for index, start_url in enumerate(stage.start_urls):
                if index < resume_start_index:
                    continue
                fast_forward = resume_page_index if index == resume_start_index else 0
                walk = _StartUrlWalk(
                    portal=portal,
                    stage=stage,
                    start_url=start_url,
                    start_url_index=index,
                    max_pages=max_pages,
                    state=state,
                    on_page=on_page,
                )
                if self._walk_start_url_browser(
                    walk,
                    browser=browser,
                    browser_cfg=browser_cfg,
                    fast_forward_pages=fast_forward,
                ):
                    break
        finally:
            browser.close()

        if resume_state is None:
            state.raise_if_unreachable()
        log.info(
            "discovery run complete (browser)",
            portal_id=portal.id,
            mode=mode,
            listings=len(state.listings),
        )
        return DiscoveryRun(
            portal_id=portal.id,
            mode=mode,
            run_id=run_id,
            started_at=started_at,
            listings=state.listings,
            fetched_urls=state.fetched_urls,
        )

    def _walk_start_url_browser(
        self,
        walk: _StartUrlWalk,
        *,
        browser: ListingPageBrowser,
        browser_cfg: BrowserConfig,
        fast_forward_pages: int,
    ) -> bool:
        """Paginate one ``start_url`` via the browser. Returns ``True`` if the run should stop entirely."""

        portal, stage, state = walk.portal, walk.stage, walk.state
        absolute_start = urljoin(portal.base_url + "/", walk.start_url.lstrip("/"))
        state.fetched_urls.append(absolute_start)
        response = browser.navigate(
            absolute_start,
            wait_for_selector=browser_cfg.wait_for_selector,
            wait_until=browser_cfg.wait_until,
            timeout_ms=browser_cfg.navigation_timeout_ms,
        )

        page_index = 0
        # Fast-forward: replay navigation/clicks through already-completed
        # pages with no absorption or persistence. A killed browser session
        # has no stable mid-crawl URL to jump back to, so it must be
        # re-driven from the start up to where it previously reached.
        # Guarded on stage.pagination: _advance_browser_page asserts
        # pagination is configured, but on_page also fires for a portal
        # with no pagination block (its one page still gets absorbed before
        # the "no pagination -> stop" check). A kill in the narrow window
        # before that run is marked completed could persist a resume_state
        # with page_index=1 for such a portal; without this guard, resuming
        # it would crash instead of harmlessly re-walking page 1.
        while page_index < fast_forward_pages and stage.pagination is not None:
            next_response = self._advance_browser_page(
                browser=browser,
                stage=stage,
                browser_cfg=browser_cfg,
                response=response,
                absolute_start=absolute_start,
                page_index=page_index,
                fetched_urls=state.fetched_urls,
            )
            if next_response is None:
                return False
            response = next_response
            page_index += 1

        while True:
            if walk.max_pages is not None and page_index >= walk.max_pages:
                return False
            if response.status_code >= 400:
                state.record_fetch_error(response, response.final_url)
                return False
            state.pages_loaded += 1
            new_count, stop = self._absorb_listings(
                items_seq=self._iter_html_listings(
                    portal, stage, response, response.final_url, state.run_id
                ),
                listings=state.listings,
                emitted=state.emitted_external_ids,
                stage=stage,
                mode=state.mode,
                seen=state.seen_external_ids,
            )
            if walk.on_page is not None:
                new_listings = state.listings[-new_count:] if new_count else []
                walk.on_page(
                    new_listings,
                    {
                        "start_url_index": walk.start_url_index,
                        "page_index": page_index + 1,
                        "page": {"index": page_index, "url": response.final_url},
                    },
                )
            if stop:
                return _listing_cap_reached(stage, state.mode, state.listings)
            if stage.pagination is None or new_count == 0:
                return False

            next_response = self._advance_browser_page(
                browser=browser,
                stage=stage,
                browser_cfg=browser_cfg,
                response=response,
                absolute_start=absolute_start,
                page_index=page_index,
                fetched_urls=state.fetched_urls,
            )
            if next_response is None:
                return False
            response = next_response
            page_index += 1

    def _advance_browser_page(
        self,
        *,
        browser: ListingPageBrowser,
        stage: DiscoveryStage,
        browser_cfg: Any,
        response: HttpResponse,
        absolute_start: str,
        page_index: int,
        fetched_urls: list[str],
    ) -> HttpResponse | None:
        """Run the configured pagination step; return the next page response or ``None``.

        ``None`` signals "stop paginating" (button exhausted, no next URL,
        or the URL would not change).
        """

        pagination = stage.pagination
        assert pagination is not None  # caller guards
        if pagination.strategy == "click_button":
            assert pagination.next_selector is not None
            clicked = browser.click_next(
                pagination.next_selector,
                wait_for_selector=(pagination.wait_for_selector or browser_cfg.wait_for_selector),
                timeout_ms=browser_cfg.navigation_timeout_ms,
            )
            if not clicked:
                return None
            next_response = browser.content()
            fetched_urls.append(next_response.final_url)
            return next_response

        next_url = build_strategy(pagination).next_url(
            start_url=absolute_start,
            current_url=response.final_url,
            response=response,
            page_index=page_index,
        )
        if next_url is None or next_url == response.final_url:
            return None
        fetched_urls.append(next_url)
        return browser.navigate(
            next_url,
            wait_for_selector=browser_cfg.wait_for_selector,
            wait_until=browser_cfg.wait_until,
            timeout_ms=browser_cfg.navigation_timeout_ms,
        )

    def _absorb_listings(
        self,
        *,
        items_seq: Iterable[DiscoveredListing],
        listings: list[DiscoveredListing],
        emitted: set[str],
        stage: DiscoveryStage,
        mode: str,
        seen: set[str] | None,
    ) -> tuple[int, bool]:
        """Apply dedup + seen/max-listings stops; return ``(new_count, stop)``.

        ``stop`` ends the current start URL. Whether it also ends the run is
        decided by :func:`_listing_cap_reached`: a seen listing says nothing
        about the other start URLs, which may be separate feeds.
        """

        new_count = 0
        stop = False
        for listing in items_seq:
            if mode == "incremental" and seen is not None and listing.external_id in seen:
                stop = True
                break
            if listing.external_id in emitted:
                continue
            emitted.add(listing.external_id)
            listings.append(listing)
            new_count += 1
            if _listing_cap_reached(stage, mode, listings):
                stop = True
                break
        return new_count, stop

    def _build_listing_browser(self, portal: PortalConfig) -> ListingPageBrowser:
        """Build the per-portal Playwright browser used for click-driven
        pagination, wiring auth scoping and crawler-policy callbacks
        from the policy-wrapped HTTP client when present.

        Playwright is imported lazily so the JSON-only happy path does
        not pay the dependency cost.
        """

        if self._listing_browser_factory is not None:
            return self._listing_browser_factory(portal)
        from opencareerbazaar_ingestion.discovery.listing_browser import (
            PlaywrightListingPageBrowser,
        )

        return PlaywrightListingPageBrowser(
            portal_id=portal.id,
            user_agent=portal.request.user_agent,
            extra_headers=self._request_headers(portal),
            navigation_timeout_ms=(
                portal.discovery.browser.navigation_timeout_ms
                if portal.discovery.browser
                else 30_000
            ),
            auth_origin=portal.base_url,
            enforce_url=getattr(self._http, "enforce", None),
            is_allowed=getattr(self._http, "is_allowed", None),
        )

    def _iter_json_listings(
        self,
        portal: PortalConfig,
        stage: DiscoveryStage,
        response: HttpResponse,
        source_page_url: str,
        run_id: str,
    ) -> Iterable[DiscoveredListing]:
        payload = response.json()
        items = self._iter_items(payload, stage.items_path)
        # mypy: stage.{external_id_path,listing_url_path} are guaranteed
        # non-None in JSON mode by the config validator.
        assert stage.external_id_path is not None and stage.listing_url_path is not None
        for item in items:
            external_id = extract(item, stage.external_id_path)
            listing_url_raw = extract(item, stage.listing_url_path)
            if external_id is None or listing_url_raw is None:
                continue
            posted_at = None
            if stage.posted_at_path:
                posted_at = _parse_datetime(extract(item, stage.posted_at_path))
            resolved = urljoin(source_page_url, str(listing_url_raw))
            canonical = canonicalize_url(
                resolved,
                source_page_url=source_page_url,
                base_url=portal.base_url,
            )
            yield DiscoveredListing(
                portal_id=portal.id,
                listing_url=resolved,
                canonical_url=canonical,
                external_id=str(external_id),
                source_page_url=source_page_url,
                posted_at=posted_at,
                discovered_at=self._clock(),
                run_id=run_id,
            )

    def _iter_html_listings(
        self,
        portal: PortalConfig,
        stage: DiscoveryStage,
        response: HttpResponse,
        source_page_url: str,
        run_id: str,
    ) -> Iterable[DiscoveredListing]:
        # Imported lazily so the JSON-only happy path doesn't pull bs4.
        from bs4 import BeautifulSoup

        cfg = stage.listing_links
        assert cfg is not None  # guaranteed by the config validator
        parser_name = "lxml-xml" if cfg.parser == "xml" else "lxml"
        soup = BeautifulSoup(response.text, parser_name)
        pattern = re.compile(cfg.external_id_pattern) if cfg.external_id_pattern else None

        for element in soup.select(cfg.selector):
            raw_href: object
            if cfg.href_source == "text":
                raw_href = element.get_text(strip=True)
            else:
                raw_href = element.get(cfg.href_attribute)
            if not isinstance(raw_href, str) or not raw_href:
                continue
            resolved = urljoin(source_page_url, raw_href)
            canonical = canonicalize_url(
                resolved,
                source_page_url=source_page_url,
                base_url=portal.base_url,
            )
            external_id = _extract_external_id(canonical, pattern)
            if external_id is None:
                continue
            yield DiscoveredListing(
                portal_id=portal.id,
                listing_url=resolved,
                canonical_url=canonical,
                external_id=external_id,
                source_page_url=source_page_url,
                posted_at=None,
                discovered_at=self._clock(),
                run_id=run_id,
            )

    def _iter_rss_listings(
        self,
        portal: PortalConfig,
        stage: DiscoveryStage,
        response: HttpResponse,
        source_page_url: str,
        run_id: str,
    ) -> Iterable[DiscoveredListing]:
        from bs4 import BeautifulSoup

        cfg = stage.rss_items
        assert cfg is not None  # guaranteed by the config validator
        soup = BeautifulSoup(response.text, "lxml-xml")
        id_selector = cfg.external_id_selector or cfg.link_selector
        ext_pattern = re.compile(cfg.external_id_pattern) if cfg.external_id_pattern else None

        for item in soup.select(cfg.items_selector):
            link_el = item.select_one(cfg.link_selector)
            if link_el is None:
                continue
            raw_link = read_element_value(link_el, cfg.link_value)
            if not raw_link:
                continue
            if cfg.link_template is not None:
                raw_link = cfg.link_template.format(link=raw_link.strip())
            resolved = urljoin(source_page_url, raw_link)
            canonical = canonicalize_url(
                resolved,
                source_page_url=source_page_url,
                base_url=portal.base_url,
            )

            external_id = _resolve_rss_external_id(
                item,
                id_selector=id_selector,
                value_mode=cfg.external_id_value,
                ext_pattern=ext_pattern,
                canonical_url=canonical,
            )
            if external_id is None:
                continue

            posted_at = None
            if cfg.posted_at_selector:
                posted_el = item.select_one(cfg.posted_at_selector)
                if posted_el is not None:
                    raw_posted = read_element_value(posted_el, cfg.posted_at_value)
                    posted_at = _parse_rss_datetime(raw_posted)

            yield DiscoveredListing(
                portal_id=portal.id,
                listing_url=resolved,
                canonical_url=canonical,
                external_id=external_id,
                source_page_url=source_page_url,
                posted_at=posted_at,
                discovered_at=self._clock(),
                run_id=run_id,
            )

    @staticmethod
    def _iter_items(payload: object, items_path: str) -> Iterable[object]:
        items = payload if items_path in ("$", "") else extract(payload, items_path)
        if items is None:
            return []
        if isinstance(items, list):
            return items
        # If a portal points items_path at a dict, callers can wrap it as a
        # single-element list; we do not silently coerce.
        raise TypeError(
            f"items_path={items_path!r} did not resolve to a list (got {type(items).__name__})"
        )


def _extract_external_id(canonical_url: str, pattern: re.Pattern[str] | None) -> str | None:
    """Pull an external_id out of a canonical listing URL.

    With an explicit regex pattern, the named group ``id`` is required.
    Without a pattern, the last non-empty path segment is used.
    """

    if pattern is not None:
        m = pattern.search(canonical_url)
        if not m:
            return None
        try:
            return m.group("id")
        except IndexError:
            # First captured group as a fallback for patterns without a name.
            return m.group(1) if m.groups() else None
    path = urlsplit(canonical_url).path.rstrip("/")
    if not path:
        return None
    return path.rsplit("/", 1)[-1] or None


def _parse_datetime(value: object) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Lever returns ms since epoch.
        if value > 10**12:
            return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    if isinstance(value, str):
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def _resolve_rss_external_id(
    item: Any,
    *,
    id_selector: str | None,
    value_mode: str,
    ext_pattern: re.Pattern[str] | None,
    canonical_url: str,
) -> str | None:
    """Resolve an RSS item's external id.

    Tries the configured selector + value mode first, applies the
    optional regex (preferring a named ``id`` group, then the first
    capture group), and falls back to the canonical URL's final path
    segment so feeds without a stable id field still produce stable ids.
    """

    id_el = item.select_one(id_selector) if id_selector else None
    raw_id = read_element_value(id_el, value_mode) if id_el is not None else None
    if raw_id is not None:
        if ext_pattern is not None:
            match = ext_pattern.search(raw_id)
            if match:
                groups = match.groupdict()
                candidate = groups.get("id") or (match.group(1) if match.groups() else None)
                if candidate:
                    return candidate
        else:
            stripped = raw_id.strip()
            if stripped:
                return stripped
    return _extract_external_id(canonical_url, None)


def _parse_rss_datetime(value: str | None) -> datetime | None:
    """Parse an RSS ``pubDate`` (RFC 2822) into a UTC ``datetime``.

    Falls back to ``_parse_datetime`` for ISO-8601-shaped values.
    """

    if not value:
        return None
    from email.utils import parsedate_to_datetime

    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return _parse_datetime(value)
    if dt is None:
        return _parse_datetime(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt
