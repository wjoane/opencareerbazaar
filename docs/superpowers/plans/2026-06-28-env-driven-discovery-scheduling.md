# Env-Driven Discovery Scheduling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the single `dispatch_due_portal_scans` beat task with two mode-specific tasks (`dispatch_due_full_scans` / `dispatch_due_incremental_scans`) driven by `DISCOVERY_FULL_INTERVAL_MINUTES` and `DISCOVERY_INCREMENTAL_INTERVAL_MINUTES` env vars, and make all 23 enabled portals participate in both cadences with demo caps removed.

**Architecture:** Two independent Celery beat tasks fire on fixed intervals (configurable via env). Each calls a refactored `PortalSchedulerService.find_due_portal_ids(portals, mode)` that queries `ingestion_runs` per-mode to decide which portals are due. Downstream normalization/enhancement/dedup stages are event-driven via the outbox chain and require no changes.

**Tech Stack:** Python 3.12, Celery 5, SQLAlchemy 2 ORM, Pydantic Settings, PyYAML, pytest + SQLite in-memory for unit tests.

## Global Constraints

- Never use stdlib `logging.getLogger` or loguru directly — always `from jobfitengine_shared.logging import get_logger`.
- Log messages are short static strings; variable data goes in keyword args: `log.info("msg", key=val)`.
- All tests run via `make test` (Docker). Unit tests must not connect to a real DB, broker, or LLM.
- Do not silently change public interfaces — update tests in the same commit as the code change.
- Delete `apps/api/celerybeat-schedule` before restarting Celery beat after Task 3 lands (stale beat state).

---

## File Map

| File | Action | Purpose |
|------|--------|---------|
| `apps/api/app/core/config.py` | Modify | Add `discovery_full_interval_minutes` and `discovery_incremental_interval_minutes` settings |
| `.env-example` | Modify | Document the two new env vars |
| `apps/api/tests/test_settings.py` | Modify | Assert new settings have correct defaults |
| `apps/api/app/services/ingestion/scheduler.py` | Modify | Refactor `find_due_portal_ids` to accept `mode`; track last-run per mode |
| `apps/api/tests/test_scheduler_service.py` | Create | Unit tests for mode-aware scheduler |
| `apps/api/app/workers/ingestion_tasks.py` | Modify | Remove `dispatch_due_portal_scans`; add `dispatch_due_full_scans` + `dispatch_due_incremental_scans`; extract `_load_enabled_portals` helper |
| `apps/api/app/workers/celery_app.py` | Modify | Update `task_routes` and `beat_schedule` |
| `apps/api/tests/test_ingestion_tasks.py` | Modify | Replace tests referencing removed task; add tests for two new tasks |
| `config/portals.yml` | Modify | Remove demo caps; add `stop_when_seen: false` on full stages; add `incremental:` to 17 portals; remove `interval_minutes` from 6 existing incremental stages |
| `apps/api/tests/test_portals_config.py` | Create | Validate all enabled portals have both stages, no caps, no interval_minutes |

---

## Task 1: Add Discovery Interval Settings

**Files:**
- Modify: `apps/api/app/core/config.py`
- Modify: `.env-example`
- Modify: `apps/api/tests/test_settings.py`

**Interfaces:**
- Produces: `settings.discovery_full_interval_minutes: int` and `settings.discovery_incremental_interval_minutes: int` consumed by Task 2 (scheduler) and Task 3 (beat schedule)

- [ ] **Step 1: Write the failing test**

Append to `apps/api/tests/test_settings.py`:

```python
def test_discovery_interval_settings_defaults():
    s = Settings()
    assert s.discovery_full_interval_minutes == 1440
    assert s.discovery_incremental_interval_minutes == 60
```

- [ ] **Step 2: Run test to verify it fails**

```
make test args="-k test_discovery_interval_settings_defaults"
```

Expected: `AttributeError: 'Settings' object has no attribute 'discovery_full_interval_minutes'`

- [ ] **Step 3: Add settings to config.py**

In `apps/api/app/core/config.py`, insert after the `outbox_drain_batch_size` field (line 124):

```python
    # Discovery scheduling — controls how often beat dispatches full and
    # incremental discovery across all portals. Intervals are global; per-portal
    # interval_minutes values in portals.yml are ignored.
    discovery_full_interval_minutes: int = 1440
    discovery_incremental_interval_minutes: int = 60
```

- [ ] **Step 4: Add to .env-example**

In `.env-example`, append after the `# --- Outbox drain` block:

```
# --- Discovery scheduling (M18) ---
# How often beat dispatches a full re-sweep of all portals (default: daily).
DISCOVERY_FULL_INTERVAL_MINUTES=1440
# How often beat dispatches incremental discovery for portals that are due (default: hourly).
DISCOVERY_INCREMENTAL_INTERVAL_MINUTES=60
```

- [ ] **Step 5: Run test to verify it passes**

```
make test args="-k test_discovery_interval_settings_defaults"
```

Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add apps/api/app/core/config.py .env-example apps/api/tests/test_settings.py
git commit -m "feat: add DISCOVERY_FULL/INCREMENTAL_INTERVAL_MINUTES settings (M18)"
```

---

## Task 2: Refactor Scheduler to Mode-Aware Dispatch

**Files:**
- Modify: `apps/api/app/services/ingestion/scheduler.py`
- Create: `apps/api/tests/test_scheduler_service.py`

**Interfaces:**
- Consumes: `settings.discovery_full_interval_minutes`, `settings.discovery_incremental_interval_minutes` (Task 1)
- Produces:
  - `PortalSchedulerService.find_due_portal_ids(portals: Iterable[PortalConfig], mode: Literal["full", "incremental"], *, now: datetime | None = None) -> list[str]`
  - `build_scheduler_service() -> PortalSchedulerService` (unchanged, from `factories.py`)

- [ ] **Step 1: Write the failing tests**

Create `apps/api/tests/test_scheduler_service.py`:

```python
"""Unit tests for PortalSchedulerService mode-aware scheduling."""
from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from _support import configure_sqlite_savepoints

from app.db.base import Base
from app.models import IngestionPortal, IngestionRun
from app.services.ingestion.scheduler import PortalSchedulerService
from jobfitengine_ingestion import load_portal_config


def _engine():
    return configure_sqlite_savepoints(
        create_engine(
            "sqlite:///:memory:",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    )


def _session_factory(engine) -> sessionmaker[Session]:
    Base.metadata.create_all(engine)
    return sessionmaker(engine)


def _portal_yaml(portal_id: str, has_incremental: bool = True) -> str:
    incremental_block = """
      incremental:
        start_urls: ["/jobs"]
        stop_when_seen: true""" if has_incremental else ""
    return f"""
version: 1
portals:
  - id: {portal_id}
    name: Test Portal
    enabled: true
    base_url: https://test.example.com
    default_driver: json_api
    discovery:
      full:
        start_urls: ["/jobs"]
        stop_when_seen: false{incremental_block}
    scraping:
      driver: json_api
      fields: {{}}
"""


def _load_portal(portal_id: str, tmp_path, has_incremental: bool = True):
    f = tmp_path / "portals.yml"
    f.write_text(_portal_yaml(portal_id, has_incremental))
    doc = load_portal_config(str(f))
    return doc.portals[0]


def _insert_portal_row(session: Session, portal_id: str) -> IngestionPortal:
    row = IngestionPortal(portal_id=portal_id, name=portal_id)
    session.add(row)
    session.flush()
    return row


def _insert_run(
    session: Session,
    portal_uid: uuid.UUID,
    mode: str,
    status: str,
    started_at: datetime,
) -> IngestionRun:
    run = IngestionRun(
        portal_uid=portal_uid,
        mode=mode,
        status=status,
        started_at=started_at,
    )
    session.add(run)
    session.flush()
    return run


NOW = datetime(2026, 6, 28, 12, 0, 0, tzinfo=timezone.utc)
FULL_INTERVAL = 1440   # minutes (daily)
INC_INTERVAL  = 60     # minutes (hourly)


@pytest.fixture()
def sf(tmp_path):
    return _session_factory(_engine())


@contextmanager
def _scheduler(sf, full_minutes=FULL_INTERVAL, inc_minutes=INC_INTERVAL):
    with patch("app.services.ingestion.scheduler.settings") as mock_settings:
        mock_settings.discovery_full_interval_minutes = full_minutes
        mock_settings.discovery_incremental_interval_minutes = inc_minutes
        yield PortalSchedulerService(session_factory=sf)


# --- full mode ---

def test_full_due_when_portal_has_never_been_ingested(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "full", now=NOW)
    assert result == ["p1"]


def test_full_due_when_no_completed_full_run_exists(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "running", NOW - timedelta(minutes=10))
        s.commit()
    # running run → not due (in-flight guard)
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "full", now=NOW)
    assert result == []


def test_full_skipped_when_run_in_progress(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "running", NOW - timedelta(minutes=5))
        s.commit()
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "full", now=NOW)
    assert result == []


def test_full_due_when_last_full_run_is_overdue(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "completed", NOW - timedelta(minutes=FULL_INTERVAL + 1))
        s.commit()
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "full", now=NOW)
    assert result == ["p1"]


def test_full_not_due_when_last_full_run_is_recent(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "completed", NOW - timedelta(minutes=FULL_INTERVAL - 10))
        s.commit()
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "full", now=NOW)
    assert result == []


# --- incremental mode ---

def test_incremental_skipped_when_portal_has_no_incremental_stage(sf, tmp_path):
    portal = _load_portal("p1", tmp_path, has_incremental=False)
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "incremental", now=NOW)
    assert result == []


def test_incremental_skipped_when_no_completed_full_run(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        # Portal exists but no completed full run
        _insert_run(s, row.id, "full", "running", NOW - timedelta(minutes=10))
        s.commit()
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "incremental", now=NOW)
    assert result == []


def test_incremental_due_after_first_full_run_completes(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "completed", NOW - timedelta(minutes=INC_INTERVAL + 1))
        s.commit()
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "incremental", now=NOW)
    assert result == ["p1"]


def test_incremental_due_when_last_incremental_run_is_overdue(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "completed", NOW - timedelta(hours=25))
        _insert_run(s, row.id, "incremental", "completed", NOW - timedelta(minutes=INC_INTERVAL + 1))
        s.commit()
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "incremental", now=NOW)
    assert result == ["p1"]


def test_incremental_not_due_when_last_incremental_run_is_recent(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "completed", NOW - timedelta(hours=25))
        _insert_run(s, row.id, "incremental", "completed", NOW - timedelta(minutes=INC_INTERVAL - 5))
        s.commit()
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "incremental", now=NOW)
    assert result == []


def test_incremental_skipped_when_run_in_progress(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "completed", NOW - timedelta(hours=25))
        _insert_run(s, row.id, "full", "running", NOW - timedelta(minutes=5))
        s.commit()
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "incremental", now=NOW)
    assert result == []
```

- [ ] **Step 2: Run tests to verify they fail**

```
make test args="-k test_scheduler_service"
```

Expected: `TypeError: find_due_portal_ids() takes 2 positional arguments but 3 were given` (or similar — old signature doesn't accept `mode`)

- [ ] **Step 3: Rewrite scheduler.py**

Replace `apps/api/app/services/ingestion/scheduler.py` in full:

```python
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
from jobfitengine_shared.logging import get_logger

from app.core.config import settings
from app.models import IngestionPortal, IngestionRun

log = get_logger("ingestion", "general")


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
```

- [ ] **Step 4: Run tests to verify they pass**

```
make test args="-k test_scheduler_service"
```

Expected: all 10 tests PASS

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/ingestion/scheduler.py apps/api/tests/test_scheduler_service.py
git commit -m "feat: refactor PortalSchedulerService to accept mode for per-mode interval tracking (M18)"
```

---

## Task 3: Replace Beat Task with Two Mode-Specific Tasks

**Files:**
- Modify: `apps/api/app/workers/ingestion_tasks.py`
- Modify: `apps/api/app/workers/celery_app.py`
- Modify: `apps/api/tests/test_ingestion_tasks.py`

**Interfaces:**
- Consumes: `PortalSchedulerService.find_due_portal_ids(portals, mode)` (Task 2); `settings.discovery_full_interval_minutes` / `settings.discovery_incremental_interval_minutes` (Task 1)
- Produces:
  - Task `app.workers.ingestion_tasks.dispatch_due_full_scans` → `{"due": int, "dispatched": list, "reason"?: str}`
  - Task `app.workers.ingestion_tasks.dispatch_due_incremental_scans` → same shape
  - `dispatch_due_portal_scans` is **removed**

- [ ] **Step 1: Update the tests**

Replace the full contents of `apps/api/tests/test_ingestion_tasks.py`:

```python
"""Unit tests for Celery-wrapped ingestion tasks.

Focuses on behaviours the task layer adds on top of the M7 services —
chiefly the safety guards needed for the scheduler ticks that run every
hour (incremental) and day (full) in the dev compose stack.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from app.core.config import settings
from app.workers import ingestion_tasks
from app.workers.ingestion_tasks import (
    dispatch_due_full_scans,
    dispatch_due_incremental_scans,
)


def test_dispatch_full_no_ops_when_portals_config_missing(
    tmp_path: Path, monkeypatch
) -> None:
    missing = tmp_path / "does-not-exist.yml"
    monkeypatch.setattr(settings, "portals_config_path", str(missing))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    result = dispatch_due_full_scans()
    assert result == {"due": 0, "dispatched": [], "reason": "config_missing"}


def test_dispatch_incremental_no_ops_when_portals_config_missing(
    tmp_path: Path, monkeypatch
) -> None:
    missing = tmp_path / "does-not-exist.yml"
    monkeypatch.setattr(settings, "portals_config_path", str(missing))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    result = dispatch_due_incremental_scans()
    assert result == {"due": 0, "dispatched": [], "reason": "config_missing"}


def test_dispatch_warns_once_per_missing_path(
    tmp_path: Path, monkeypatch
) -> None:
    """Missing config emits one warning per distinct path regardless of how many ticks fire."""
    missing_a = tmp_path / "a.yml"
    missing_b = tmp_path / "b.yml"
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    with patch.object(ingestion_tasks, "logger") as logger_mock:
        monkeypatch.setattr(settings, "portals_config_path", str(missing_a))
        dispatch_due_full_scans()
        dispatch_due_full_scans()
        dispatch_due_incremental_scans()
        assert logger_mock.warn.call_count == 1

        monkeypatch.setattr(settings, "portals_config_path", str(missing_b))
        dispatch_due_full_scans()
        dispatch_due_incremental_scans()
        assert logger_mock.warn.call_count == 2

        warned_paths = {
            call.kwargs.get("portals_config_path")
            for call in logger_mock.warn.call_args_list
        }
        assert warned_paths == {str(missing_a), str(missing_b)}


def test_dispatch_rewarns_when_path_disappears_again(
    tmp_path: Path, monkeypatch
) -> None:
    """missing → exists → missing should warn twice for the same path."""
    path = tmp_path / "portals.yml"
    monkeypatch.setattr(settings, "portals_config_path", str(path))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    class _StubDoc:
        def enabled_portals(self):
            return []

    class _StubService:
        def find_due_portal_ids(self, _portals, _mode):
            return []

    monkeypatch.setattr(ingestion_tasks, "load_portal_config", lambda _p: _StubDoc())
    monkeypatch.setattr(ingestion_tasks, "build_scheduler_service", lambda: _StubService())

    with patch.object(ingestion_tasks, "logger") as logger_mock:
        dispatch_due_full_scans()
        dispatch_due_full_scans()
        assert logger_mock.warn.call_count == 1
        assert str(path) in ingestion_tasks._missing_portals_paths_warned

        path.write_text("version: 1\nportals: []\n")
        result = dispatch_due_full_scans()
        assert result.get("reason") != "config_missing"
        assert str(path) not in ingestion_tasks._missing_portals_paths_warned
        assert logger_mock.warn.call_count == 1

        path.unlink()
        dispatch_due_full_scans()
        dispatch_due_full_scans()
        assert logger_mock.warn.call_count == 2


def test_dispatch_full_calls_full_discovery_for_due_portals(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "portals.yml"
    path.write_text("version: 1\nportals: []\n")
    monkeypatch.setattr(settings, "portals_config_path", str(path))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    class _StubDoc:
        def enabled_portals(self):
            return []

    class _StubService:
        def find_due_portal_ids(self, _portals, _mode):
            return ["portal-a", "portal-b"]

    mock_delay = MagicMock()
    mock_delay.return_value.id = "task-1"

    monkeypatch.setattr(ingestion_tasks, "load_portal_config", lambda _p: _StubDoc())
    monkeypatch.setattr(ingestion_tasks, "build_scheduler_service", lambda: _StubService())
    monkeypatch.setattr(ingestion_tasks.run_portal_full_discovery, "delay", mock_delay)

    result = dispatch_due_full_scans()

    assert result["due"] == 2
    assert len(result["dispatched"]) == 2
    assert mock_delay.call_count == 2
    mock_delay.assert_any_call("portal-a")
    mock_delay.assert_any_call("portal-b")


def test_dispatch_incremental_calls_incremental_discovery_for_due_portals(
    tmp_path: Path, monkeypatch
) -> None:
    path = tmp_path / "portals.yml"
    path.write_text("version: 1\nportals: []\n")
    monkeypatch.setattr(settings, "portals_config_path", str(path))
    monkeypatch.setattr(ingestion_tasks, "_missing_portals_paths_warned", set())

    class _StubDoc:
        def enabled_portals(self):
            return []

    class _StubService:
        def find_due_portal_ids(self, _portals, _mode):
            return ["portal-a"]

    mock_delay = MagicMock()
    mock_delay.return_value.id = "task-1"

    monkeypatch.setattr(ingestion_tasks, "load_portal_config", lambda _p: _StubDoc())
    monkeypatch.setattr(ingestion_tasks, "build_scheduler_service", lambda: _StubService())
    monkeypatch.setattr(ingestion_tasks.run_portal_incremental_discovery, "delay", mock_delay)

    result = dispatch_due_incremental_scans()

    assert result["due"] == 1
    assert len(result["dispatched"]) == 1
    mock_delay.assert_called_once_with("portal-a")


def test_dispatch_due_scrape_jobs_no_ops_when_config_missing(monkeypatch) -> None:
    import app.workers.ingestion_tasks as t
    monkeypatch.setattr(t.settings, "portals_config_path", "/nonexistent.yml")
    assert t.dispatch_due_scrape_jobs()["reason"] == "config_missing"


def test_dispatch_due_portal_scans_removed() -> None:
    """Guard against accidental re-introduction of the removed task."""
    assert not hasattr(ingestion_tasks, "dispatch_due_portal_scans"), (
        "dispatch_due_portal_scans was removed in M18 and must not be re-added. "
        "Use dispatch_due_full_scans or dispatch_due_incremental_scans instead."
    )
```

- [ ] **Step 2: Run tests to verify they fail**

```
make test args="-k test_ingestion_tasks"
```

Expected: `ImportError: cannot import name 'dispatch_due_full_scans'` and `test_dispatch_due_portal_scans_removed` FAIL (task still exists).

- [ ] **Step 3: Rewrite ingestion_tasks.py**

Replace the module docstring and task functions in `apps/api/app/workers/ingestion_tasks.py`. The full new file:

```python
"""Celery tasks orchestrating ingestion (M7 decoupled architecture).

Task surface:

* :func:`dispatch_due_full_scans` — scheduler tick: enqueues full discovery
  tasks for portals whose last full run is older than
  ``DISCOVERY_FULL_INTERVAL_MINUTES``.
* :func:`dispatch_due_incremental_scans` — scheduler tick: enqueues incremental
  discovery tasks for portals whose last incremental run is older than
  ``DISCOVERY_INCREMENTAL_INTERVAL_MINUTES``.
* :func:`run_portal_full_discovery` / :func:`run_portal_incremental_discovery`
  — discovery producer: paginates one portal, upserts refs, enqueues scrape jobs.
* :func:`dispatch_due_scrape_jobs` — beat-driven dispatcher: leases eligible
  scrape_jobs and routes each to :func:`scrape_listing`.
* :func:`scrape_listing` — consumer: processes one leased scrape_jobs row.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

from jobfitengine_ingestion import load_portal_config
from jobfitengine_ingestion.config import PortalConfig
from jobfitengine_shared.logging import get_logger

from app.core.config import settings
from app.services.ingestion import (
    build_discovery_service,
    build_dispatch_service,
    build_scheduler_service,
    build_scrape_worker,
)
from app.workers.celery_app import celery_app

logger = get_logger("ingestion", "general")

_missing_portals_paths_warned: set[str] = set()


def _load_enabled_portals() -> list[PortalConfig] | None:
    """Load enabled portals from config; log a deduplicated warning when the file is missing."""
    config_path = settings.portals_config_path
    if not os.path.exists(config_path):
        if config_path not in _missing_portals_paths_warned:
            logger.warn(
                "portals config not found, skipping discovery dispatch",
                portals_config_path=config_path,
            )
            _missing_portals_paths_warned.add(config_path)
        return None
    _missing_portals_paths_warned.discard(config_path)
    return load_portal_config(config_path).enabled_portals()


def _find_portal(portal_id: str) -> PortalConfig:
    doc = load_portal_config(settings.portals_config_path)
    for portal in doc.portals:
        if portal.id == portal_id:
            return portal
    raise ValueError(f"unknown portal_id {portal_id!r}")


def _portal_id_for_job(scrape_job_id: str) -> str | None:
    from app.db import get_session_factory
    from app.models import IngestionPortal, ScrapeJob
    sf = get_session_factory()
    with sf() as session:
        job = session.get(ScrapeJob, uuid.UUID(scrape_job_id))
        if job is None:
            return None
        portal = session.get(IngestionPortal, job.portal_uid)
        return portal.portal_id if portal else None


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.dispatch_due_full_scans",
    bind=False,
)
def dispatch_due_full_scans() -> dict[str, Any]:
    """Scheduler tick: enqueue full discovery tasks for portals that are due."""
    portals = _load_enabled_portals()
    if portals is None:
        return {"due": 0, "dispatched": [], "reason": "config_missing"}
    due_ids = build_scheduler_service().find_due_portal_ids(portals, "full")
    dispatched = [
        {"portal_id": pid, "task_id": run_portal_full_discovery.delay(pid).id}
        for pid in due_ids
    ]
    logger.info("dispatch_due_full_scans", due=len(due_ids), dispatched=len(dispatched))
    return {"due": len(due_ids), "dispatched": dispatched}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.dispatch_due_incremental_scans",
    bind=False,
)
def dispatch_due_incremental_scans() -> dict[str, Any]:
    """Scheduler tick: enqueue incremental discovery tasks for portals that are due."""
    portals = _load_enabled_portals()
    if portals is None:
        return {"due": 0, "dispatched": [], "reason": "config_missing"}
    due_ids = build_scheduler_service().find_due_portal_ids(portals, "incremental")
    dispatched = [
        {"portal_id": pid, "task_id": run_portal_incremental_discovery.delay(pid).id}
        for pid in due_ids
    ]
    logger.info("dispatch_due_incremental_scans", due=len(due_ids), dispatched=len(dispatched))
    return {"due": len(due_ids), "dispatched": dispatched}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.run_portal_full_discovery",
    bind=False,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def run_portal_full_discovery(portal_id: str) -> dict[str, Any]:
    """Discovery producer: paginate portal, upsert refs, enqueue scrape jobs (full mode)."""
    portal = _find_portal(portal_id)
    summary = build_discovery_service().run_for_portal(portal, mode="full")
    logger.info("discovery complete", portal_id=portal_id, run_id=str(summary.run_id),
                discovered=summary.discovered, enqueued=summary.enqueued)
    return {"run_id": str(summary.run_id), "portal_id": portal_id,
            "discovered": summary.discovered, "enqueued": summary.enqueued}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.run_portal_incremental_discovery",
    bind=False,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def run_portal_incremental_discovery(portal_id: str) -> dict[str, Any]:
    """Discovery producer: paginate portal, upsert refs, enqueue scrape jobs (incremental)."""
    portal = _find_portal(portal_id)
    summary = build_discovery_service().run_for_portal(portal, mode="incremental")
    logger.info("discovery complete", portal_id=portal_id, run_id=str(summary.run_id),
                discovered=summary.discovered, enqueued=summary.enqueued)
    return {"run_id": str(summary.run_id), "portal_id": portal_id,
            "discovered": summary.discovered, "enqueued": summary.enqueued}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.scrape_listing",
    bind=False,
)
def scrape_listing(scrape_job_id: str) -> dict[str, Any]:
    """Consumer: process one leased scrape_jobs row."""
    worker = build_scrape_worker()
    portal_id = _portal_id_for_job(scrape_job_id)
    if portal_id is None:
        logger.warn("job skipped (portal not found)", scrape_job_id=scrape_job_id)
        return {"scrape_job_id": scrape_job_id, "skipped": True}
    worker.run_one(uuid.UUID(scrape_job_id), _find_portal(portal_id))
    return {"scrape_job_id": scrape_job_id}


@celery_app.task(  # type: ignore[untyped-decorator]
    name="app.workers.ingestion_tasks.dispatch_due_scrape_jobs",
    bind=False,
)
def dispatch_due_scrape_jobs() -> dict[str, Any]:
    """Beat-driven dispatcher: lease eligible scrape_jobs and route to scrape_listing."""
    if not os.path.exists(settings.portals_config_path):
        return {"dispatched": 0, "reason": "config_missing"}
    doc = load_portal_config(settings.portals_config_path)
    svc = build_dispatch_service(send=lambda jid: scrape_listing.delay(str(jid)))
    count = svc.dispatch(doc.enabled_portals())
    return {"dispatched": count}
```

- [ ] **Step 4: Update celery_app.py**

In `apps/api/app/workers/celery_app.py`, replace the `task_routes` dict and `beat_schedule` dict:

```python
celery_app.conf.task_routes = {
    "app.workers.ingestion_tasks.dispatch_due_full_scans": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.dispatch_due_incremental_scans": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.run_portal_full_discovery": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.run_portal_incremental_discovery": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.dispatch_due_scrape_jobs": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.scrape_listing": {"queue": "scraping"},
    "app.workers.normalization_tasks.normalize_listing": {"queue": "normalization"},
    "app.workers.enhancement_tasks.enhance_version": {"queue": "enhancement"},
    "app.workers.dedup_tasks.deduplicate_version": {"queue": "deduplication"},
    # Cross-cutting maintenance dispatcher; rides the beat-driven ingestion queue.
    "app.workers.outbox_tasks.drain_stalled_outboxes": {"queue": "ingestion"},
}

# Celery beat schedules.
celery_app.conf.beat_schedule = {
    "ingestion-dispatch-due-full-scans": {
        "task": "app.workers.ingestion_tasks.dispatch_due_full_scans",
        "schedule": settings.discovery_full_interval_minutes * 60,
    },
    "ingestion-dispatch-due-incremental-scans": {
        "task": "app.workers.ingestion_tasks.dispatch_due_incremental_scans",
        "schedule": settings.discovery_incremental_interval_minutes * 60,
    },
    "ingestion-dispatch-due-scrape-jobs": {
        "task": "app.workers.ingestion_tasks.dispatch_due_scrape_jobs",
        "schedule": settings.scrape_dispatch_interval_seconds,
    },
    "drain-stalled-outboxes": {
        "task": "app.workers.outbox_tasks.drain_stalled_outboxes",
        "schedule": settings.outbox_drain_interval_seconds,
    },
}
```

- [ ] **Step 5: Run tests to verify they pass**

```
make test args="-k test_ingestion_tasks or test_celery_queue_topology"
```

Expected: all tests PASS (queue topology test should still pass since routed queue names are unchanged)

- [ ] **Step 6: Delete stale beat state**

```bash
rm -f apps/api/celerybeat-schedule
```

- [ ] **Step 7: Commit**

```bash
git add apps/api/app/workers/ingestion_tasks.py \
        apps/api/app/workers/celery_app.py \
        apps/api/tests/test_ingestion_tasks.py \
        apps/api/celerybeat-schedule
git commit -m "feat: replace dispatch_due_portal_scans with mode-specific beat tasks (M18)"
```

---

## Task 4: Update portals.yml

**Files:**
- Modify: `config/portals.yml`
- Create: `apps/api/tests/test_portals_config.py`

**Interfaces:**
- Produces: All 23 enabled portals have both `full:` and `incremental:` stages; no stage has `max_listings`; no incremental stage has `interval_minutes`; all full stages have explicit `stop_when_seen: false`.

- [ ] **Step 1: Write the failing validation test**

Create `apps/api/tests/test_portals_config.py`:

```python
"""Validate production portals.yml structure after M18 cap removal."""
from __future__ import annotations

import pytest
from jobfitengine_ingestion import load_portal_config


@pytest.fixture(scope="module")
def portals():
    doc = load_portal_config("config/portals.yml")
    return [p for p in doc.portals if p.enabled]


def test_all_enabled_portals_have_full_stage(portals):
    missing = [p.id for p in portals if p.discovery.full is None]
    assert not missing, f"portals missing full stage: {missing}"


def test_all_enabled_portals_have_incremental_stage(portals):
    missing = [p.id for p in portals if p.discovery.incremental is None]
    assert not missing, f"portals missing incremental stage: {missing}"


def test_no_full_stage_has_max_listings_cap(portals):
    capped = [p.id for p in portals if p.discovery.full and p.discovery.full.max_listings is not None]
    assert not capped, f"portals with max_listings on full stage: {capped}"


def test_no_incremental_stage_has_max_listings_cap(portals):
    capped = [
        p.id for p in portals
        if p.discovery.incremental and p.discovery.incremental.max_listings is not None
    ]
    assert not capped, f"portals with max_listings on incremental stage: {capped}"


def test_no_incremental_stage_has_interval_minutes(portals):
    with_interval = [
        p.id for p in portals
        if p.discovery.incremental and p.discovery.incremental.interval_minutes is not None
    ]
    assert not with_interval, (
        f"portals with interval_minutes on incremental stage (now controlled by settings): "
        f"{with_interval}"
    )


def test_all_full_stages_have_stop_when_seen_false(portals):
    wrong = [
        p.id for p in portals
        if p.discovery.full and p.discovery.full.stop_when_seen is not False
    ]
    assert not wrong, (
        f"portals whose full stage has stop_when_seen != false "
        f"(full sweeps must re-scrape all listings): {wrong}"
    )
```

- [ ] **Step 2: Run tests to verify they fail**

```
make test args="-k test_portals_config"
```

Expected: multiple failures — portals missing incremental stages, portals with max_listings caps, stop_when_seen not False on full stages, interval_minutes present on 6 incremental stages.

- [ ] **Step 3: Update portals.yml — apply changes to all enabled portals**

The edit pattern is the same for every portal. Below is the full specification:

**For every enabled portal's `full:` stage:**
1. Add `stop_when_seen: false` (immediately under the `full:` key, before `start_urls`)
2. Remove the `max_listings: N` line
3. If `pagination.max_pages` exists and is ≤ 10: change to `50`

**For every enabled portal's `incremental:` stage (existing 6 portals):**
1. Remove `interval_minutes: 720`
2. Remove `max_listings: N` if present

**For every enabled portal WITHOUT an `incremental:` stage (17 portals below): add one.**

The incremental stage copies `items_path`, `external_id_path`, `listing_url_path`, `posted_at_path` from `full:` and adds `stop_when_seen: true`. For portals with a paginated full stage, also copy the `pagination:` block but set `max_pages: 3`.

**Complete eu-remote-jobs example (before → after):**

Before:
```yaml
    discovery:
      full:
        start_urls:
          - "/wp-json/wp/v2/job-listings?per_page=5&page=1"
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "link"
        posted_at_path: "date_gmt"
        pagination:
          strategy: page_param
          url_template: "/wp-json/wp/v2/job-listings?per_page=5&page={page}"
          start_page: 2
          max_pages: 3
          stop_when_empty: true
        max_listings: 15
```

After:
```yaml
    discovery:
      full:
        stop_when_seen: false
        start_urls:
          - "/wp-json/wp/v2/job-listings?per_page=5&page=1"
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "link"
        posted_at_path: "date_gmt"
        pagination:
          strategy: page_param
          url_template: "/wp-json/wp/v2/job-listings?per_page=5&page={page}"
          start_page: 2
          max_pages: 50
          stop_when_empty: true
      incremental:
        stop_when_seen: true
        start_urls:
          - "/wp-json/wp/v2/job-listings?per_page=5&page=1"
        items_path: "$"
        external_id_path: "id"
        listing_url_path: "link"
        posted_at_path: "date_gmt"
        pagination:
          strategy: page_param
          url_template: "/wp-json/wp/v2/job-listings?per_page=5&page={page}"
          start_page: 2
          max_pages: 3
          stop_when_empty: true
```

**Incremental start_urls and discovery fields for the 17 portals that need new stages** (copy from their full stage; add `stop_when_seen: true` and the pagination block where applicable):

| Portal | start_urls (same as full) | Has pagination in full? |
|--------|--------------------------|------------------------|
| `eu-remote-jobs` | `/wp-json/wp/v2/job-listings?per_page=5&page=1` | Yes (page_param) |
| `realworkfromanywhere` | `/` | Yes (max_pages: 3) |
| `weworkremotely` | `/remote-jobs.rss` | No |
| `workew` | `/wp-json/wp/v2/job-listings?per_page=5&page=1` | Yes (page_param) |
| `workingnomads` | `/api/exposed_jobs/` | No |
| `jobbnorge` | `/v1/Jobs?results=5&page=1&orderby=Published` | Yes (page_param) |
| `jobicy` | `/api/v2/remote-jobs?count=20` | No |
| `remotive` | `/api/remote-jobs` | No |
| `personio` | `/xml` | No |
| `teamtailor` | `/jobs.rss` | No |
| `france-travail` | `/offres/recherche?motsCles=developpeur&range=0-9` | Yes (page_param) |
| `bundesagentur` | `/jobboerse/jobsuche-service/pc/v4/jobs?was=entwickler&size=5&page=1` | Yes (page_param) |
| `reed` | `/jobs/software-developer-jobs?pageno=1` | Yes (page_param) |
| `themuse` | `/api/public/jobs?page=1` | Yes (page_param) |
| `remoteok` | `/api` | No |
| `icims` | `/api/jobs?limit=5&page=1` | Yes (page_param) |
| `arbetsformedlingen` | `/search?q=developer&limit=5&offset=0` | Yes (page_param) |

For portals without pagination: the incremental block only needs `stop_when_seen: true` and `start_urls`. For portals with pagination: copy the full `pagination:` block but set `max_pages: 3`.

Apply all changes to `config/portals.yml`.

- [ ] **Step 4: Run tests to verify they pass**

```
make test args="-k test_portals_config"
```

Expected: all 6 tests PASS

- [ ] **Step 5: Run the full test suite to catch regressions**

```
make test
```

Expected: all tests PASS

- [ ] **Step 6: Commit**

```bash
git add config/portals.yml apps/api/tests/test_portals_config.py
git commit -m "feat: remove demo caps and add incremental stages to all portals (M18)"
```
