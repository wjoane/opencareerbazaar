"""Pagination strategies used by :class:`DiscoveryService`.

Each strategy maps a *current page URL* (plus its HTTP response) to the
URL of the next page (or ``None`` to halt). Strategies are pure
functions of their config; they do not perform IO. The discovery service
owns the fetch loop and the safety controls: ``max_pages`` (incremental
runs only — full runs are unbounded), always stopping on an empty page,
HTTP error handling, and stopping on a previously-seen id (incremental
runs only).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urljoin

from opencareerbazaar_ingestion.config import PaginationConfig
from opencareerbazaar_ingestion.http import HttpResponse


class PaginationStrategy(Protocol):
    @property
    def name(self) -> str: ...

    def next_url(
        self,
        *,
        start_url: str,
        current_url: str,
        response: HttpResponse,
        page_index: int,
    ) -> str | None: ...


@dataclass(frozen=True)
class PageParamStrategy:
    """Generate page URLs from a template.

    The template is resolved relative to ``start_url``; substituting
    ``{page}`` (and, equivalently, ``{cursor}``) with the next page index.
    ``page_index`` starts at ``0`` for the start_url itself.
    """

    name: str = "page_param"
    url_template: str = "/page/{page}"
    start_page: int = 2
    step: int = 1

    def next_url(
        self,
        *,
        start_url: str,
        current_url: str,
        response: HttpResponse,
        page_index: int,
    ) -> str | None:
        next_page = self.start_page + page_index * self.step
        rendered = self.url_template.format(page=next_page, cursor=next_page)
        return urljoin(start_url, rendered)


@dataclass(frozen=True)
class NextLinkStrategy:
    """Follow a CSS-selected anchor for the next-page URL.

    The latest HTTP response is parsed with BeautifulSoup; the first
    matching element's ``href_attribute`` is resolved against
    ``current_url``.
    """

    name: str = "next_link"
    next_selector: str = "a[rel='next']"
    href_attribute: str = "href"

    def next_url(
        self,
        *,
        start_url: str,
        current_url: str,
        response: HttpResponse,
        page_index: int,
    ) -> str | None:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(response.text, "lxml")
        element = soup.select_one(self.next_selector)
        if element is None:
            return None
        href = element.get(self.href_attribute)
        if not isinstance(href, str) or not href:
            return None
        return urljoin(current_url, href)


def build_strategy(config: PaginationConfig) -> PaginationStrategy:
    """Resolve a :class:`PaginationConfig` into a concrete strategy."""

    if config.strategy == "page_param":
        # Validator guarantees url_template is set for page_param.
        assert config.url_template is not None
        return PageParamStrategy(
            url_template=config.url_template,
            start_page=config.start_page,
            step=config.step,
        )
    if config.strategy == "next_link":
        assert config.next_selector is not None
        return NextLinkStrategy(
            next_selector=config.next_selector,
            href_attribute=config.href_attribute,
        )
    raise ValueError(f"Unknown pagination strategy: {config.strategy!r}")
