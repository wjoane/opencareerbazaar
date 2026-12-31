"""Response contracts for the read-only admin pipeline-monitoring API (M24).

The matching-observability contracts (M30-T4) live here too: they answer
"is the matching loop healthy?" per finalized profile and follow the same
read-only admin pattern.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel

from app.models.matching import MatchModelStatus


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


class MatchLabelCounts(BaseModel):
    """``match_scores`` counts by source for one profile (M30-T4)."""

    llm: int = 0
    model: int = 0
    feedback: int = 0


class MatchOutboxDepth(BaseModel):
    """Open ``match_scoring_jobs`` counts by status for one profile (M30-T4)."""

    queued: int = 0
    in_progress: int = 0
    failed: int = 0


class MatchActiveModelSummary(BaseModel):
    """The profile's ACTIVE ``match_models`` row, projected for the dashboard."""

    extractor: str
    holdout_mae: Decimal | None
    holdout_r2: Decimal | None
    trained_at: datetime | None
    label_count: int


class MatchLastTrainingSummary(BaseModel):
    """The profile's most recent training, whatever its outcome.

    ``rejected`` without a holdout score means the training itself failed.
    """

    status: MatchModelStatus
    at: datetime
    holdout_r2: Decimal | None


class MatchProfileOverview(BaseModel):
    """One row of the matching-loop health view: everything for one profile."""

    profile_id: uuid.UUID
    profile_name: str
    label_counts: MatchLabelCounts
    outbox_depth: MatchOutboxDepth
    active_model: MatchActiveModelSummary | None
    last_training: MatchLastTrainingSummary | None
    pending_drift_count: int
    last_trickle_run_at: datetime | None


class MatchOverviewResponse(BaseModel):
    """Per-finalized-profile matching-loop health, plus the shared drift floor.

    ``drift_min_labels`` is echoed at the top level so the UI can render each
    row's pending drift as ``count / threshold`` without hardcoding the setting.
    """

    drift_min_labels: int
    profiles: list[MatchProfileOverview]
