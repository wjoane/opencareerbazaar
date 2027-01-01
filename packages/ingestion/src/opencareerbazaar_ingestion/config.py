"""Portal configuration schemas and YAML loader.

Administrators describe portals in ``portals.yml`` (or a path pointed at by
``PORTALS_CONFIG_PATH``). The loader resolves ``${VAR}`` placeholders in
string values against the OS environment, then validates the whole
document with Pydantic before the rest of the package touches it.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from opencareerbazaar_shared.text import is_url_safe_slug

_ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)\}")

# Portal IDs become filesystem path segments in the artifact store and
# log/metric labels downstream. Restrict to a URL-safe slug so they can
# never traverse out of the artifact root (e.g. ``../etc``) or collide
# with shell/OS-special characters.
_PORTAL_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,62}[a-z0-9]$|^[a-z0-9]$")


def is_valid_portal_id(value: str) -> bool:
    """Return True iff ``value`` is a safe portal-id slug.

    Slugs are 1–64 chars, lowercase alphanumeric plus ``-`` / ``_``, and
    must start and end with an alphanumeric character.
    """

    return bool(_PORTAL_ID_PATTERN.match(value))


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AuthConfig(_Strict):
    type: Literal["bearer_env"]
    token_env: str


class RequestConfig(_Strict):
    user_agent: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    auth: AuthConfig | None = None


class RateLimit(_Strict):
    requests_per_minute: int = 60
    concurrency: int = 1


class AtsTemplateConfig(_Strict):
    """Marks a portal as an ATS template expanded per registered company.

    ``system`` is the ATS system id (e.g. ``ashby``). Template fields
    (``base_url``, ``start_urls``, ``detail_url_template``, pagination
    ``url_template``) carry the literal token ``{site}``, substituted per
    company at discovery time via :func:`materialize_ats_portal`.
    """

    system: str


class PaginationConfig(_Strict):
    """Optional pagination policy applied after a start_url has been fetched.

    Three strategies are supported:

    * ``page_param`` — generates additional URLs from ``url_template`` by
      substituting ``{page}`` (or ``{cursor}``). Iteration starts at
      ``start_page`` and increments by ``step``. Suitable for ``/page/N``
      paths and ``?page=N`` query parameters.

    * ``next_link`` — parses the most recent HTML response with
      BeautifulSoup, follows the first anchor matched by ``next_selector``
      and resolves its ``href_attribute`` relative to the current URL.

    * ``click_button`` — for JS-rendered listing pages where pagination is
      driven by clicking an element. Implies browser-driven discovery
      (Playwright). The discovery loop keeps the same page across clicks,
      so any in-place DOM mutation by the SPA is preserved. After each
      click the loop waits for ``wait_for_selector`` (if set) or for a
      URL change before re-extracting listings.

    Common safety controls:

    * ``max_pages`` caps the total number of fetched pages per start_url,
      including the start_url itself. Only enforced for incremental
      discovery runs — a full run always paginates until a fetched page
      contributes no new listings, regardless of ``max_pages``.
    * Pagination always halts when a fetched page contributes zero *new*
      listings (after canonical-URL + external-id deduplication). That
      covers both literally empty pages and pages whose links are all
      duplicates of earlier pages. This is not configurable.
    * Any HTTP 4xx/5xx ends pagination immediately for that start_url.
    """

    strategy: Literal["page_param", "next_link", "click_button"]
    max_pages: int = 5

    # page_param
    url_template: str | None = None
    start_page: int = 2
    step: int = 1

    # next_link + click_button
    next_selector: str | None = None
    href_attribute: str = "href"

    # click_button only
    wait_for_selector: str | None = None

    @model_validator(mode="after")
    def _strategy_requirements(self) -> "PaginationConfig":
        if self.max_pages < 1:
            raise ValueError("max_pages must be >= 1")
        if self.strategy == "page_param" and not self.url_template:
            raise ValueError("pagination.url_template is required for strategy=page_param")
        if self.strategy in ("next_link", "click_button") and not self.next_selector:
            raise ValueError(
                f"pagination.next_selector is required for strategy={self.strategy}"
            )
        return self


class BrowserConfig(_Strict):
    """Browser settings for JS-rendered discovery pages.

    Set ``discovery.browser`` when the listing page needs Playwright to
    render. Use the pagination strategy ``click_button`` to advance
    through pages by clicking an element instead of fetching a URL.
    """

    wait_for_selector: str | None = None
    wait_until: Literal["load", "domcontentloaded", "networkidle"] = "domcontentloaded"
    navigation_timeout_ms: int = 30_000


class RssItemsConfig(_Strict):
    """RSS-feed listing extraction (parsed with ``lxml-xml``).

    Each ``items_selector`` match yields a discovered listing. The
    listing URL comes from ``link_selector`` (text by default, or an
    attribute via ``link_value: attr:<name>`` for Atom-style
    ``<link href="..."/>`` feeds). The ``external_id`` is taken from
    ``external_id_selector`` (defaults to the link element) and
    optionally narrowed by ``external_id_pattern`` (a regex with a named
    group ``id``).
    """

    items_selector: str = "item"
    link_selector: str = "link"
    link_value: str = "text"  # "text" | "attr:<name>"
    link_template: str | None = None  # "/job/{link}" for feeds that carry only an id
    external_id_selector: str | None = None  # default = link_selector
    external_id_value: str = "text"
    external_id_pattern: str | None = None
    posted_at_selector: str | None = None
    posted_at_value: str = "text"


class ListingLinksConfig(_Strict):
    """HTML- or XML-mode listing extraction from a board index page.

    The selector picks elements out of the parsed document. The listing
    URL is read either from an attribute (``href_source: attribute``,
    default) or from the element's text content (``href_source: text`` —
    useful for sitemap ``<loc>`` elements).

    ``external_id_pattern`` is a regex applied to the resolved URL — the
    named group ``id`` provides the external identifier. If no pattern is
    given, the URL's final path segment (after canonicalization) is used.

    ``parser`` toggles between BeautifulSoup's HTML and XML parsers; XML
    is required for sitemap-style sources where elements like ``<loc>``
    must be returned with their namespace-naive names intact.
    """

    selector: str
    href_attribute: str = "href"
    href_source: Literal["attribute", "text"] = "attribute"
    external_id_pattern: str | None = None
    parser: Literal["html", "xml"] = "html"


class DiscoveryStage(_Strict):
    """A portal's discovery configuration, run in both full and incremental modes.

    The same stage config drives both a full sweep and an incremental
    poll; only the runtime behavior differs, and that difference is
    hardcoded in :class:`~opencareerbazaar_ingestion.discovery.service.DiscoveryService`
    rather than configured here:

    * Full runs never stop early on a previously-seen external id, ignore
      ``pagination.max_pages`` and ``max_listings``, and paginate until a
      page contributes no new listings.
    * Incremental runs leave a start URL as soon as a previously-seen
      external id is encountered, and honor ``pagination.max_pages`` and ``max_listings``.

    A stage runs in exactly one mode:

    * **JSON mode** — set ``items_path``, ``external_id_path``,
      ``listing_url_path``; the stage GETs each ``start_urls`` entry and
      reads listings from the JSON response.
    * **HTML mode** — set ``listing_links``; the stage GETs each
      ``start_urls`` entry and selects elements from the (HTML or XML)
      response.
    * **RSS mode** — set ``rss_items``; the stage GETs each
      ``start_urls`` entry (an RSS feed) and yields one listing per
      ``<item>``.
    """

    start_urls: list[str]
    items_path: str = "$"
    external_id_path: str | None = None
    listing_url_path: str | None = None
    posted_at_path: str | None = None
    listing_links: ListingLinksConfig | None = None
    rss_items: RssItemsConfig | None = None
    pagination: PaginationConfig | None = None
    browser: BrowserConfig | None = None
    interval_minutes: int | None = None
    max_listings: int | None = None
    """Cap on total listings emitted by an incremental run. Useful for demos
    and for capping expensive (e.g., Playwright) runs. Ignored by full runs.
    ``None`` = unlimited."""

    @model_validator(mode="after")
    def _click_button_requires_browser(self) -> "DiscoveryStage":
        if (
            self.pagination is not None
            and self.pagination.strategy == "click_button"
            and self.browser is None
        ):
            # Inject defaults rather than fail: click_button implies browser
            # mode and the rest of the config (selectors, base URL) is enough
            # to drive it.
            object.__setattr__(self, "browser", BrowserConfig())
        return self

    @property
    def requires_browser(self) -> bool:
        return self.browser is not None

    @field_validator("start_urls")
    @classmethod
    def _non_empty(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("start_urls must contain at least one entry")
        return value

    @model_validator(mode="after")
    def _one_mode(self) -> "DiscoveryStage":
        json_mode = self.external_id_path is not None and self.listing_url_path is not None
        html_mode = self.listing_links is not None
        rss_mode = self.rss_items is not None
        modes = [json_mode, html_mode, rss_mode]
        if sum(modes) > 1:
            raise ValueError(
                "discovery stage must configure exactly one of JSON paths, "
                "listing_links, or rss_items"
            )
        if not any(modes):
            raise ValueError(
                "discovery stage requires JSON paths, listing_links, or rss_items"
            )
        return self

    @property
    def mode(self) -> str:
        if self.rss_items is not None:
            return "rss"
        if self.listing_links is not None:
            return "html"
        return "json"


class DetailSelect(_Strict):
    by: Literal["external_id"] = "external_id"
    items_path: str
    id_path: str


class FeedSelect(_Strict):
    """How the ``rss_feed`` driver locates the matching ``<item>``.

    ``items_selector`` picks the items out of the parsed feed
    (default ``"item"``). For each item, ``id_selector`` selects the
    element holding the identifier; ``id_value`` controls how the value
    is read (``"text"`` or ``"attr:<name>"``). When ``id_pattern`` is
    set, the regex is applied to the value and the named group ``id``
    (or the first capture group) is compared against ``external_id``.
    """

    items_selector: str = "item"
    id_selector: str = "link"
    id_value: str = "text"  # "text" | "attr:<name>"
    id_pattern: str | None = None


class ScrapingConfig(_Strict):
    driver: str
    input: Literal["remote", "feed_split"] = "remote"
    detail_url_template: str | None = None
    detail_select: DetailSelect | None = None
    enrich_url_template: str | None = None
    """JSON endpoint fetched once per listing of a json_api ``feed_split`` portal.
    Its response is available to ``fields`` under ``detail``. For feeds that
    leave out the full ad text."""
    feed: FeedSelect | None = None
    fields: dict[str, Any]
    # Playwright-specific knobs. Ignored by other drivers.
    wait_for_selector: str | None = None
    wait_until: Literal["load", "domcontentloaded", "networkidle"] = "networkidle"
    navigation_timeout_ms: int = 30_000
    inter_request_delay_ms: int = 0

    @model_validator(mode="after")
    def _validate_input_mode(self) -> "ScrapingConfig":
        if self.detail_url_template is None and self.detail_select is None:
            raise ValueError(
                "scraping must define detail_url_template or detail_select"
            )
        if self.enrich_url_template is not None and (
            self.input != "feed_split" or self.driver != "json_api"
        ):
            raise ValueError(
                "scraping.enrich_url_template requires input=feed_split and driver=json_api"
            )
        if self.input == "feed_split":
            if self.driver == "json_api" and self.detail_select is None:
                raise ValueError(
                    "scraping.input=feed_split with driver=json_api requires detail_select"
                )
            if self.driver == "rss_feed" and self.feed is None:
                raise ValueError(
                    "scraping.input=feed_split with driver=rss_feed requires feed"
                )
            if self.driver not in ("json_api", "rss_feed"):
                raise ValueError(
                    f"scraping.input=feed_split is not supported for driver {self.driver!r}"
                )
        if (
            self.input == "remote"
            and self.detail_select is not None
            and self.detail_url_template is None
        ):
            raise ValueError(
                "scraping.input=remote with detail_select requires detail_url_template; "
                "the decoupled worker cannot reuse the discovery fetch cache — "
                "use input=feed_split instead"
            )
        return self


class PortalConfig(_Strict):
    id: str
    name: str
    enabled: bool = True
    icon: str | None = None
    base_url: str
    default_driver: str
    request: RequestConfig = Field(default_factory=RequestConfig)
    rate_limit: RateLimit = Field(default_factory=RateLimit)
    ats: AtsTemplateConfig | None = None
    discovery: DiscoveryStage
    scraping: ScrapingConfig
    normalization: Any = None
    # Deprecated since M21: enhancement is configured document-level and runs
    # post-dedup on clusters. The per-portal block is tolerated but ignored.
    enhancement: Any = None

    @field_validator("id")
    @classmethod
    def _id_is_slug(cls, value: str) -> str:
        if not is_valid_portal_id(value):
            raise ValueError(
                f"invalid portal id {value!r}: must be 1-64 chars, lowercase "
                "alphanumeric plus '-' / '_', starting and ending with an "
                "alphanumeric character"
            )
        return value

    @field_validator("icon")
    @classmethod
    def _icon_filename_shape(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if "/" in value or "\\" in value:
            raise ValueError("icon must be a bare filename (no path separators)")
        if len(value) > 64:
            raise ValueError("icon filename must be ≤ 64 characters")
        if not value.lower().endswith((".svg", ".png", ".webp")):
            raise ValueError("icon must end with .svg, .png, or .webp")
        return value

    @model_validator(mode="after")
    def _ats_template_has_site(self) -> "PortalConfig":
        if self.ats is None:
            return self
        candidates: list[str] = [self.base_url]
        if self.scraping.detail_url_template:
            candidates.append(self.scraping.detail_url_template)
        candidates.extend(self.discovery.start_urls)
        if self.discovery.pagination and self.discovery.pagination.url_template:
            candidates.append(self.discovery.pagination.url_template)
        if not any("{site}" in c for c in candidates):
            raise ValueError(
                "ats portal config must contain a '{site}' placeholder in "
                "base_url, start_urls, detail_url_template, or pagination.url_template"
            )
        return self


class PortalConfigDocument(_Strict):
    version: Literal[1]
    portals: list[PortalConfig]
    # Owned and parsed by opencareerbazaar_enhancement.load_enhancement_config;
    # carried here only so the strict document model tolerates the key.
    enhancement: Any = None

    @field_validator("portals")
    @classmethod
    def _unique_ids(cls, value: list[PortalConfig]) -> list[PortalConfig]:
        seen: set[str] = set()
        for portal in value:
            if portal.id in seen:
                raise ValueError(f"duplicate portal id: {portal.id}")
            seen.add(portal.id)
        return value

    def enabled_portals(self) -> list[PortalConfig]:
        return [p for p in self.portals if p.enabled]

    def find(self, portal_id: str) -> PortalConfig:
        for portal in self.portals:
            if portal.id == portal_id:
                return portal
        raise KeyError(portal_id)


def _resolve_env(value: Any, env: dict[str, str]) -> Any:
    if isinstance(value, str):
        def replace(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in env:
                raise KeyError(f"Environment variable not set: {name}")
            return env[name]

        return _ENV_PATTERN.sub(replace, value)
    if isinstance(value, list):
        return [_resolve_env(item, env) for item in value]
    if isinstance(value, dict):
        return {k: _resolve_env(v, env) for k, v in value.items()}
    return value


def load_portal_config(
    path: str | Path,
    *,
    env: dict[str, str] | None = None,
) -> PortalConfigDocument:
    """Load and validate a ``portals.yml``-shaped document from ``path``."""

    text = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if data is None:
        raise ValueError(f"Portal config at {path} is empty")
    resolved = _resolve_env(data, env if env is not None else dict(os.environ))
    return PortalConfigDocument.model_validate(resolved)


def _replace_site(value: Any, slug: str) -> Any:
    if isinstance(value, str):
        return value.replace("{site}", slug)
    if isinstance(value, list):
        return [_replace_site(v, slug) for v in value]
    if isinstance(value, dict):
        return {k: _replace_site(v, slug) for k, v in value.items()}
    return value


def materialize_ats_portal(portal: PortalConfig, slug: str) -> PortalConfig:
    """Return a concrete (non-template) PortalConfig with ``{site}`` → ``slug``.

    Substitutes the literal substring ``{site}`` only (so ``{external_id}`` /
    ``{page}`` / ``{cursor}`` survive) and clears ``ats`` so the result is never
    re-expanded. Raises ``ValueError`` for a slug that is not URL-safe.
    """
    if not is_url_safe_slug(slug):
        raise ValueError(f"unsafe ATS slug: {slug!r}")
    data = portal.model_dump(mode="python")
    data["ats"] = None
    return PortalConfig.model_validate(_replace_site(data, slug))
