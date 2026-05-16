"""Driver registry: maps driver name -> driver class."""

from __future__ import annotations

from typing import Type

from jobfitengine_ingestion.scrapers.base import BaseScraperDriver
from jobfitengine_ingestion.scrapers.html import HtmlScraperDriver
from jobfitengine_ingestion.scrapers.json_api import JsonApiScraperDriver
from jobfitengine_ingestion.scrapers.playwright_driver import PlaywrightScraperDriver
from jobfitengine_ingestion.scrapers.rss_feed import RssFeedScraperDriver


class DriverRegistry:
    def __init__(self) -> None:
        self._drivers: dict[str, Type[BaseScraperDriver]] = {}

    def register(self, driver_cls: Type[BaseScraperDriver]) -> None:
        if not driver_cls.name or driver_cls.name == "base":
            raise ValueError(f"Driver class {driver_cls!r} must set a non-empty name")
        if driver_cls.name in self._drivers:
            raise ValueError(f"Driver already registered: {driver_cls.name}")
        self._drivers[driver_cls.name] = driver_cls

    def get(self, name: str) -> Type[BaseScraperDriver]:
        if name not in self._drivers:
            raise KeyError(f"No scraper driver registered for {name!r}")
        return self._drivers[name]

    def names(self) -> list[str]:
        return sorted(self._drivers)


def default_registry() -> DriverRegistry:
    registry = DriverRegistry()
    registry.register(JsonApiScraperDriver)
    registry.register(HtmlScraperDriver)
    registry.register(PlaywrightScraperDriver)
    registry.register(RssFeedScraperDriver)
    return registry
