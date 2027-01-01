"""Shared Postgres persistence helpers for ingestion producer + consumer.

Free functions over a SQLAlchemy Session so DiscoveryRunService and
ScrapeWorkerService share one implementation of listing/snapshot/normalizer
writes. No HTTP, no scraping.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from opencareerbazaar_ingestion import PortalConfig, RawScrapeResult
from app.models import (
    IngestionPortal,
    NormalizerJob,
    RawListingSnapshot,
    SourceListingRef,
)


def upsert_portal(session: Session, portal: PortalConfig, *, now: datetime) -> IngestionPortal:
    row = session.execute(
        select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
    ).scalar_one_or_none()
    if row is None:
        row = IngestionPortal(
            portal_id=portal.id,
            name=portal.name,
            enabled=portal.enabled,
            icon_filename=portal.icon,
            created_at=now,
            updated_at=now,
        )
        session.add(row)
        session.flush()
        return row
    if row.name != portal.name or row.enabled != portal.enabled or row.icon_filename != portal.icon:
        row.name, row.enabled, row.icon_filename, row.updated_at = (
            portal.name,
            portal.enabled,
            portal.icon,
            now,
        )
    return row


def upsert_listing_ref(
    session: Session,
    *,
    portal_uid: uuid.UUID,
    external_id: str,
    canonical_url: str,
    listing_url: str,
    now: datetime,
) -> SourceListingRef:
    row = session.execute(
        select(SourceListingRef).where(
            SourceListingRef.portal_uid == portal_uid,
            SourceListingRef.external_id == external_id,
        )
    ).scalar_one_or_none()
    if row is None:
        row = SourceListingRef(
            portal_uid=portal_uid,
            external_id=external_id,
            canonical_url=canonical_url,
            listing_url=listing_url,
            status="active",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(row)
        session.flush()
        return row
    row.last_seen_at = now
    if row.status == "possibly_inactive":
        row.status = "active"
    if row.canonical_url != canonical_url:
        row.canonical_url = canonical_url
    if row.listing_url != listing_url:
        row.listing_url = listing_url
    return row


def record_snapshot(
    session: Session,
    *,
    portal_uid: uuid.UUID,
    listing: SourceListingRef,
    run_id: uuid.UUID | None,
    scrape_job_id: uuid.UUID | None,
    storage_key: str,
    scrape: RawScrapeResult,
    now: datetime,
) -> RawListingSnapshot:
    snap = RawListingSnapshot(
        portal_uid=portal_uid,
        source_listing_ref_uid=listing.id,
        run_uid=run_id,
        scrape_job_uid=scrape_job_id,
        driver=scrape.driver,
        storage_key=storage_key,
        content_hash=scrape.content_hash,
        http_status=scrape.http.status_code,
        partial=scrape.source_trace.partial,
        fetched_at=scrape.fetched_at,
        created_at=now,
        source_trace=scrape.source_trace.model_dump(),
    )
    session.add(snap)
    session.flush()
    listing.last_scraped_at = scrape.fetched_at
    listing.last_checked_at = scrape.fetched_at
    return snap


def link_latest_and_normalizer(
    session: Session,
    listing: SourceListingRef,
    *,
    portal_uid: uuid.UUID,
    snapshot_uid: uuid.UUID,
    content_hash: str,
    now: datetime,
) -> uuid.UUID | None:
    """Update the listing's latest pointer + record a normalizer job on change.

    Returns the id of the recorded job, which the caller publishes after commit,
    or ``None`` when the content is unchanged.
    """
    if listing.latest_content_hash == content_hash:
        return None
    listing.latest_content_hash = content_hash
    listing.latest_snapshot_uid = snapshot_uid
    job_uid = uuid.uuid4()
    session.add(
        NormalizerJob(
            id=job_uid,
            portal_uid=portal_uid,
            source_listing_ref_uid=listing.id,
            raw_snapshot_uid=snapshot_uid,
            status="queued",
            created_at=now,
        )
    )
    return job_uid
