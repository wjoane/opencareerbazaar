"""ScrapeDispatchService: reclaim stale leases, gate per-portal, and route jobs.

Postgres is the queue. The dispatcher selects eligible scrape_jobs with
FOR UPDATE SKIP LOCKED, leases them (status=in_progress + lease), and calls
``send(job_id)`` (scrape_listing.delay). Only kind='remote' jobs are gated by
per-portal concurrency + requests/minute; kind='spool' jobs are ungated.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Sequence

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from opencareerbazaar_shared.logging import Logger, get_logger

from app.models import IngestionPortal, ScrapeJob

log = get_logger("ingestion", "general")


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def request_spacing_seconds(portal: Any) -> float:
    """Seconds between two requests that keep the portal's configured rate."""
    return 60.0 / max(portal.rate_limit.requests_per_minute, 1)


def eligible_remote_query(*, portal_uid: uuid.UUID | None, limit: int) -> Select[uuid.UUID]:
    """SELECT ... FOR UPDATE SKIP LOCKED for queued remote jobs of a portal."""
    stmt = (
        select(ScrapeJob.id)
        .where(ScrapeJob.kind == "remote", ScrapeJob.status == "queued")
        .order_by(ScrapeJob.scheduled_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    if portal_uid is not None:
        stmt = stmt.where(ScrapeJob.portal_uid == portal_uid)
    return stmt


def eligible_spool_query(*, limit: int) -> Select[uuid.UUID]:
    return (
        select(ScrapeJob.id)
        .where(ScrapeJob.kind == "spool", ScrapeJob.status == "queued")
        .order_by(ScrapeJob.scheduled_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )


class ScrapeDispatchService:
    _loggers: dict[str, Logger] = {}

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        send: Callable[[uuid.UUID], None],
        clock: Callable[[], datetime] = _utcnow,
        lease_seconds: int = 600,
        batch_size: int = 50,
    ) -> None:
        self._sf = session_factory
        self._send = send
        self._clock = clock
        self._lease_seconds = lease_seconds
        self._batch_size = batch_size

    def _logger_for(self, portal_id: str) -> Logger:
        if portal_id not in self._loggers:
            self._loggers[portal_id] = get_logger("ingestion", portal_id)
        return self._loggers[portal_id]

    def dispatch(self, portals: Iterable[Any]) -> int:
        self._reclaim_expired()
        sent = self._dispatch_spool()
        for portal in portals:
            sent += self.dispatch_portal(portal)
        return sent

    def dispatch_portal(self, portal: Any) -> int:
        """Release the next remote jobs of an enabled portal, within its limits."""
        return self._dispatch_remote(portal) if portal.enabled else 0

    def seconds_until_next_release(self, portal: Any) -> float:
        """Wait before the next remote job: the batch cooldown, at least one spacing."""
        with self._sf() as session:
            release_at = session.scalar(
                select(IngestionPortal.next_remote_release_at).where(
                    IngestionPortal.portal_id == portal.id
                )
            )
        spacing = request_spacing_seconds(portal)
        if release_at is None:
            return spacing
        return max(spacing, (_as_utc(release_at) - self._clock()).total_seconds())

    def _reclaim_expired(self) -> None:
        now = self._clock()
        with self._sf() as session:
            result = session.execute(
                update(ScrapeJob)
                .where(ScrapeJob.status == "in_progress", ScrapeJob.lease_expires_at < now)
                .values(status="queued", lease_expires_at=None, locked_by=None)
            )
            session.commit()
        reclaimed = result.rowcount  # type: ignore[attr-defined]
        if reclaimed > 0:
            log.info("expired leases reclaimed", reclaimed=reclaimed)

    def _dispatch_spool(self) -> int:
        now = self._clock()
        with self._sf() as session:
            stmt = eligible_spool_query(limit=self._batch_size).where(ScrapeJob.available_at <= now)
            ids = list(session.scalars(stmt))
            self._lease(session, ids, now)
            session.commit()
        if ids:
            log.debug("spool batch dispatched", dispatched=len(ids))
        for jid in ids:
            self._send(jid)
        return len(ids)

    def _dispatch_remote(self, portal: Any) -> int:
        now = self._clock()
        plog = self._logger_for(portal.id)
        with self._sf() as session:
            portal_row = session.execute(
                select(IngestionPortal)
                .where(IngestionPortal.portal_id == portal.id)
                .with_for_update()
            ).scalar_one_or_none()
            if portal_row is None:
                return 0
            if (
                portal_row.next_remote_release_at is not None
                and _as_utc(portal_row.next_remote_release_at) > now
            ):
                plog.debug("portal skipped (rate-limited)", portal_id=portal.id)
                return 0
            in_flight_count = session.scalar(
                select(func.count())
                .select_from(ScrapeJob)
                .where(
                    ScrapeJob.portal_uid == portal_row.id,
                    ScrapeJob.kind == "remote",
                    ScrapeJob.status == "in_progress",
                )
            )
            slots = max(0, portal.rate_limit.concurrency - in_flight_count)
            if slots == 0:
                plog.debug(
                    "portal skipped (concurrency full)",
                    portal_id=portal.id,
                    in_flight=in_flight_count,
                )
                return 0
            stmt = eligible_remote_query(portal_uid=portal_row.id, limit=slots).where(
                ScrapeJob.available_at <= now
            )
            ids = list(session.scalars(stmt))
            self._lease(session, ids, now)
            if ids:
                spacing = request_spacing_seconds(portal)
                portal_row.next_remote_release_at = now + timedelta(seconds=len(ids) * spacing)
            session.commit()
        if ids:
            plog.info("remote batch dispatched", portal_id=portal.id, dispatched=len(ids))
        for jid in ids:
            self._send(jid)
        return len(ids)

    def _lease(self, session: Session, ids: Sequence[uuid.UUID], now: datetime) -> None:
        if not ids:
            return
        session.execute(
            update(ScrapeJob)
            .where(ScrapeJob.id.in_(ids))
            .values(
                status="in_progress",
                locked_by="dispatcher",
                lease_expires_at=now + timedelta(seconds=self._lease_seconds),
                started_at=now,
            )
        )


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)
