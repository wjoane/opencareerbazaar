"""Pydantic contracts for ingestion discovery, scraping, and raw artifacts."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DiscoveredListing(BaseModel):
    """A single listing reference produced by a discovery run."""

    model_config = ConfigDict(frozen=True)

    portal_id: str
    listing_url: str
    canonical_url: str
    external_id: str
    source_page_url: str
    posted_at: datetime | None = None
    discovered_at: datetime
    run_id: str


class ScrapeListingJob(BaseModel):
    """An idempotent unit of scrape work derived from a DiscoveredListing."""

    model_config = ConfigDict(frozen=True)

    portal_id: str
    listing_url: str
    canonical_url: str
    external_id: str
    source_page_url: str | None = None
    driver: str
    run_id: str


class HttpEnvelope(BaseModel):
    model_config = ConfigDict(frozen=True)

    status_code: int
    final_url: str


class SourceTrace(BaseModel):
    model_config = ConfigDict(frozen=True)

    paths: dict[str, str] = Field(default_factory=dict)
    partial: bool = False


class RawScrapeResult(BaseModel):
    """The source-specific raw artifact a scraper driver produces.

    ``canonical_url`` is strictly required at construction so scrapers
    that forget to populate it raise a ``ValidationError`` at the point
    of contact. Legacy on-disk envelopes lacking the field load via
    :meth:`from_envelope` instead of ``model_validate``.
    """

    model_config = ConfigDict(frozen=True)

    schema_version: int = 1
    portal_id: str
    listing_url: str
    canonical_url: str
    external_id: str
    driver: str
    fetched_at: datetime
    http: HttpEnvelope
    content_hash: str
    raw: dict[str, Any]
    source_trace: SourceTrace

    @classmethod
    def from_envelope(cls, data: dict[str, Any]) -> RawScrapeResult:
        """Validate a JSON envelope, backfilling ``canonical_url`` from
        ``listing_url`` when absent so legacy artifacts still load."""

        if "canonical_url" not in data:
            listing_url = data.get("listing_url")
            if isinstance(listing_url, str):
                data = {**data, "canonical_url": listing_url}
        return cls.model_validate(data)


class RawSnapshot(BaseModel):
    """A stored RawScrapeResult plus the artifact-store key it lives at."""

    model_config = ConfigDict(frozen=True)

    storage_key: str
    result: RawScrapeResult
