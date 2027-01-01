"""PortalSchedulerService: determines which portals are due for a discovery run.

Lightweight service — only needs DB access, no HTTP client or object storage.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from opencareerbazaar_ingestion import PortalConfig
from opencareerbazaar_shared.logging import Logger, get_logger

from app.core.config import settings
from app.models import IngestionPortal, IngestionRun


_STALLED_AFTER = timedelta(hours=1)


def _utcnow() -> datetime:
    return datetime.now(tz=timezone.utc)


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _last_progress(run: IngestionRun) -> datetime:
    """When *run* was started or resumed, or saved its latest page if that is later."""
    started_at = _as_utc(run.started_at)
    if not run.page_stats:
        return started_at
    return max(started_at, datetime.fromisoformat(run.page_stats[-1]["fetched_at"]))


class PortalSchedulerService:
    """Returns portal IDs that are due for a discovery run of a given mode.

    Rules:
    * For ``mode="full"``: due when no completed full run exists, or the last
      completed full run is older than ``settings.discovery_full_interval_minutes``.
    * For ``mode="incremental"``: due only if the portal has at least one
      completed full run, and the last completed incremental run is older
      than ``settings.discovery_incremental_interval_minutes``.
    * Portals with a run in status ``"running"`` are skipped for both modes,
      unless it saved no page for an hour. Its worker was killed then, and the
      next run of the same mode resumes it.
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

        if self._has_live_run(session, portal_row.id, now, log):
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

        elapsed_seconds = (now - _as_utc(last_run.started_at)).total_seconds()
        threshold_seconds = interval_minutes * 60

        due_now = elapsed_seconds >= threshold_seconds
        if due_now:
            log.info(
                "portal due",
                portal_id=portal.id,
                mode=mode,
                elapsed_minutes=round(elapsed_seconds / 60, 1),
            )
        else:
            log.debug(
                "portal not yet due",
                portal_id=portal.id,
                mode=mode,
                remaining_minutes=round((threshold_seconds - elapsed_seconds) / 60, 1),
            )
        return due_now

    @staticmethod
    def _has_live_run(session: Session, portal_uid: uuid.UUID, now: datetime, log: Logger) -> bool:
        running = session.scalars(
            select(IngestionRun).where(
                IngestionRun.portal_uid == portal_uid,
                IngestionRun.status == "running",
            )
        ).all()
        for run in running:
            last_progress = _last_progress(run)
            if now - last_progress < _STALLED_AFTER:
                return True
            log.warn(
                "stalled run ignored",
                run_id=str(run.id),
                mode=run.mode,
                last_progress=last_progress.isoformat(),
            )
        return False


def build_scheduler_service(session_factory: sessionmaker[Session]) -> PortalSchedulerService:
    return PortalSchedulerService(session_factory=session_factory)
