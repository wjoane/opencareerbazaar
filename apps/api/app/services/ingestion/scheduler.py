"""PortalSchedulerService: determines which portals are due for a discovery run.

Lightweight service — only needs DB access, no HTTP client or object storage.
"""
from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Callable, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from jobfitengine_ingestion.config import PortalConfig
from jobfitengine_shared.logging import Logger, get_logger

from app.core.config import settings
from app.models import IngestionPortal, IngestionRun


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


class PortalSchedulerService:
    """Returns portal IDs that are due for a discovery run of a given mode.

    Rules:
    * For ``mode="full"``: due when no completed full run exists, or the last
      completed full run is older than ``settings.discovery_full_interval_minutes``.
    * For ``mode="incremental"``: due only if the portal has an incremental
      stage configured, has at least one completed full run, and the last
      completed incremental run is older than
      ``settings.discovery_incremental_interval_minutes``.
    * Portals with any run currently in status ``"running"`` are skipped for
      both modes.
    * Disabled portals are always skipped.
    """

    _loggers: dict[str, Logger] = {}

    def __init__(
        self,
        *,
        session_factory: sessionmaker[Session],
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._sf = session_factory
        self._clock = clock

    def _logger_for(self, portal_id: str) -> Logger:
        if portal_id not in self._loggers:
            self._loggers[portal_id] = get_logger("ingestion", portal_id)
        return self._loggers[portal_id]

    def find_due_portal_ids(
        self,
        portals: Iterable[PortalConfig],
        mode: Literal["full", "incremental"],
        *,
        now: datetime | None = None,
    ) -> list[str]:
        """Return IDs of portals whose next discovery run of ``mode`` is due."""
        now = now or self._clock()
        interval_minutes = (
            settings.discovery_full_interval_minutes
            if mode == "full"
            else settings.discovery_incremental_interval_minutes
        )
        due: list[str] = []
        with self._sf() as session:
            for portal in portals:
                if not portal.enabled:
                    continue
                if mode == "incremental" and portal.discovery.incremental is None:
                    continue
                if self._is_due(session, portal, mode, now, interval_minutes):
                    due.append(portal.id)
        return due

    def _is_due(
        self,
        session: Session,
        portal: PortalConfig,
        mode: Literal["full", "incremental"],
        now: datetime,
        interval_minutes: int,
    ) -> bool:
        log = self._logger_for(portal.id)
        portal_row = session.execute(
            select(IngestionPortal).where(IngestionPortal.portal_id == portal.id)
        ).scalar_one_or_none()

        if portal_row is None:
            if mode == "full":
                log.info("portal due (first run)", portal_id=portal.id)
                return True
            return False  # incremental cannot run before any full run

        running = session.execute(
            select(IngestionRun).where(
                IngestionRun.portal_uid == portal_row.id,
                IngestionRun.status == "running",
            )
        ).first()
        if running is not None:
            log.debug("portal skipped (run in progress)", portal_id=portal.id)
            return False

        if mode == "incremental":
            has_full = session.execute(
                select(IngestionRun).where(
                    IngestionRun.portal_uid == portal_row.id,
                    IngestionRun.mode == "full",
                    IngestionRun.status == "completed",
                )
            ).first()
            if has_full is None:
                log.debug(
                    "portal skipped (incremental requires completed full run)",
                    portal_id=portal.id,
                )
                return False

        last_run = (
            session.execute(
                select(IngestionRun)
                .where(
                    IngestionRun.portal_uid == portal_row.id,
                    IngestionRun.mode == mode,
                    IngestionRun.status == "completed",
                )
                .order_by(IngestionRun.started_at.desc())
                .limit(1)
            )
            .scalars()
            .first()
        )

        if last_run is None:
            log.info("portal due (no prior run for mode)", portal_id=portal.id, mode=mode)
            return True

        started_at = last_run.started_at
        if started_at.tzinfo is None:
            started_at = started_at.replace(tzinfo=timezone.utc)
        elapsed_seconds = (now - started_at).total_seconds()
        threshold_seconds = interval_minutes * 60

        if elapsed_seconds < threshold_seconds:
            log.debug(
                "portal not yet due",
                portal_id=portal.id,
                mode=mode,
                remaining_minutes=round((threshold_seconds - elapsed_seconds) / 60, 1),
            )
            return False

        log.info(
            "portal due",
            portal_id=portal.id,
            mode=mode,
            elapsed_minutes=round(elapsed_seconds / 60, 1),
        )
        return True


def build_scheduler_service(session_factory: sessionmaker[Session]) -> PortalSchedulerService:
    return PortalSchedulerService(session_factory=session_factory)
