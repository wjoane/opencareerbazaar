"""Response contracts for the read-only admin pipeline-monitoring API (M24)."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel


class PipelineSummaryResponse(BaseModel):
    """Per-stage ``{status: count}`` maps, optionally portal/run scoped.

    ``listing_statuses`` and ``run_statuses`` are the two discovery-step
    charts (listing lifecycle vs run health); the rest follow the outbox
    chain ``scrape -> normalizer -> dedup -> enhancer``.
    """

    listing_statuses: dict[str, int]
    run_statuses: dict[str, int]
    scrape_statuses: dict[str, int]
    normalizer_statuses: dict[str, int]
    dedup_statuses: dict[str, int]
    enhancer_statuses: dict[str, int]


class PortalSummary(BaseModel):
    id: uuid.UUID
    portal_id: str
    name: str
    enabled: bool
    last_run_status: str | None
    last_run_started_at: datetime | None


class PortalsResponse(BaseModel):
    portals: list[PortalSummary]


class RunSummary(BaseModel):
    id: uuid.UUID
    mode: str
    status: str
    started_at: datetime
    completed_at: datetime | None
    error: str | None
    listings_discovered: int
    listings_scraped: int
    listings_partial: int
    listings_failed: int
    listings_enqueued: int
    pages_crawled: int


class RunsResponse(BaseModel):
    runs: list[RunSummary]


class PageStat(BaseModel):
    index: int | None = None
    url: str | None = None
    listings_new: int = 0
    fetched_at: datetime | None = None


class RunPagesResponse(BaseModel):
    run_id: uuid.UUID
    pages: list[PageStat]
