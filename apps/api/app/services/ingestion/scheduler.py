"""PortalSchedulerService: determines which portals are due for a discovery run.

Lightweight service — only needs DB access, no HTTP client or object storage.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from jobfitengine_ingestion.config import PortalConfig

from app.models import IngestionPortal, IngestionRun


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class PortalSchedulerService:
    """Returns (portal_id, mode) pairs that are due for a new discovery run.

    Rules:
    * An enabled portal with no completed run → (portal_id, "full").
    * After a full scan, an incremental scan is due once
      ``discovery.incremental.interval_minutes`` have elapsed since the last
      completed run of any mode.
    * Portals with a run currently in status "running" are skipped.
    * Disabled portals are skipped.
    """

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._sf = session_factory
        self._clock = clock

    def find_due_portal_ids(
        self,
        portals: Iterable[PortalConfig],
        *,
        now: datetime | None = None,
    ) -> list[tuple[str, str]]:
        """Return ``(portal_id, mode)`` pairs whose next discovery run is due."""
        now = now or self._clock()
        due: list[tuple[str, str]] = []
        with self._sf() as session:
            for portal in portals:
                if not portal.enabled:
                    continue
                result = self._check_portal(session, portal, now)
                if result is not None:
                    due.append(result)
        return due

    def _check_portal(
        self, session: Session, portal: PortalConfig, now: datetime
    ) -> tuple[str, str] | None:
        portal_row = session.execute(
            select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
        ).scalar_one_or_none()
        if portal_row is None:
            return (portal.id, "full")
        running = session.execute(
            select(IngestionRun).where(
                IngestionRun.portal_uid == portal_row.id,
                IngestionRun.status == "running",
            )
        ).first()
        if running is not None:
            return None
        has_full = session.execute(
            select(IngestionRun).where(
                IngestionRun.portal_uid == portal_row.id,
                IngestionRun.mode == "full",
                IngestionRun.status == "completed",
            )
        ).first()
        if has_full is None:
            return (portal.id, "full")
        incremental = portal.discovery.incremental
        if incremental is None or incremental.interval_minutes is None:
            return None
        last_any = session.execute(
            select(IngestionRun)
            .where(IngestionRun.portal_uid == portal_row.id, IngestionRun.status == "completed")
            .order_by(IngestionRun.started_at.desc())
            .limit(1)
        ).scalars().first()
        is_due = last_any is None
        if last_any is not None:
            started_at = last_any.started_at
            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=timezone.utc)
            is_due = (now - started_at).total_seconds() >= incremental.interval_minutes * 60
        return (portal.id, "incremental") if is_due else None


def build_scheduler_service(session_factory: sessionmaker[Session]) -> PortalSchedulerService:
    return PortalSchedulerService(session_factory=session_factory)
