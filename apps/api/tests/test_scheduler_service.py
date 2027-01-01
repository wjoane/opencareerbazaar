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
from opencareerbazaar_ingestion import load_portal_config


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


def _portal_yaml(portal_id: str) -> str:
    return f"""
version: 1
portals:
  - id: {portal_id}
    name: Test Portal
    enabled: true
    base_url: https://test.example.com
    default_driver: json_api
    discovery:
      start_urls: ["/jobs"]
      items_path: "results"
      external_id_path: "id"
      listing_url_path: "url"
    scraping:
      driver: json_api
      detail_url_template: "/jobs/{{external_id}}"
      fields: {{}}
"""


def _load_portal(portal_id: str, tmp_path):
    f = tmp_path / "portals.yml"
    f.write_text(_portal_yaml(portal_id))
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
FULL_INTERVAL = 1440  # minutes (daily)
INC_INTERVAL = 60  # minutes (hourly)


@pytest.fixture()
def sf():
    return _session_factory(_engine())


@contextmanager
def _scheduler(sf, full_minutes=FULL_INTERVAL, inc_minutes=INC_INTERVAL):
    with patch("app.services.ingestion.scheduler.settings") as mock_settings:
        mock_settings.discovery_full_interval_minutes = full_minutes
        mock_settings.discovery_incremental_interval_minutes = inc_minutes
        yield PortalSchedulerService(session_factory=sf)


# --- logging domain ---


def test_scheduler_logs_under_portal_domain(sf, tmp_path, log_records):
    """Scheduling decisions carry a portal id, so they belong in the portal folder.

    Every log line in ``_is_due`` already passes ``portal_id=portal.id``; those
    lines must be routed to ``ingestion/<portal_id>`` rather than
    ``ingestion/general``.
    """
    portal = _load_portal("p1", tmp_path)
    with _scheduler(sf) as svc:
        svc.find_due_portal_ids([portal], "full", now=NOW)  # first run -> "portal due (first run)"

    ingestion = [r for r in log_records if r.component == "ingestion"]
    assert ingestion, "scheduler emitted no ingestion logs"
    assert all(r.domain == "p1" for r in ingestion)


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
        # No completed full run — portal row exists but only a running run
        _insert_run(s, row.id, "full", "running", NOW - timedelta(minutes=10))
        s.commit()
    # running run → not due (in-flight guard takes precedence)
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


# --- runs cut off by a killed worker ---


@pytest.mark.parametrize(
    ("last_page_minutes_ago", "result"), [(None, ["p1"]), (61, ["p1"]), (59, [])]
)
def test_run_without_a_new_page_for_an_hour_does_not_block(
    sf, tmp_path, last_page_minutes_ago, result
):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        run = _insert_run(s, row.id, "full", "running", NOW - timedelta(hours=5))
        if last_page_minutes_ago is not None:
            fetched_at = NOW - timedelta(minutes=last_page_minutes_ago)
            run.page_stats = [{"index": 0, "fetched_at": fetched_at.isoformat()}]
        s.commit()
    with _scheduler(sf) as svc:
        assert svc.find_due_portal_ids([portal], "full", now=NOW) == result


def test_cut_off_full_run_does_not_block_incremental_scans(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "completed", NOW - timedelta(hours=25))
        _insert_run(s, row.id, "full", "running", NOW - timedelta(hours=2))
        s.commit()
    with _scheduler(sf) as svc:
        assert svc.find_due_portal_ids([portal], "incremental", now=NOW) == ["p1"]


# --- incremental mode ---


def test_incremental_skipped_when_no_portal_row_exists(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "incremental", now=NOW)
    assert result == []


def test_incremental_skipped_when_no_completed_full_run(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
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
        _insert_run(
            s, row.id, "incremental", "completed", NOW - timedelta(minutes=INC_INTERVAL + 1)
        )
        s.commit()
    with _scheduler(sf) as svc:
        result = svc.find_due_portal_ids([portal], "incremental", now=NOW)
    assert result == ["p1"]


def test_incremental_not_due_when_last_incremental_run_is_recent(sf, tmp_path):
    portal = _load_portal("p1", tmp_path)
    with sf() as s:
        row = _insert_portal_row(s, "p1")
        _insert_run(s, row.id, "full", "completed", NOW - timedelta(hours=25))
        _insert_run(
            s, row.id, "incremental", "completed", NOW - timedelta(minutes=INC_INTERVAL - 5)
        )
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
