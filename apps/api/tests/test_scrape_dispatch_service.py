from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, event, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import IngestionPortal, ScrapeJob, SourceListingRef
from app.services.ingestion.dispatch import ScrapeDispatchService, eligible_remote_query


def _sf():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        future=True,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as c:
        c.exec_driver_sql("PRAGMA foreign_keys = ON")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)


_NOW = datetime(2026, 5, 30, tzinfo=timezone.utc)


def _seed(sf, n, kind="remote"):
    with sf() as s:
        portal = IngestionPortal(portal_id="lever", name="Lever")
        s.add(portal)
        s.flush()
        ids = []
        for i in range(n):
            ref = SourceListingRef(
                portal_uid=portal.id,
                external_id=f"x{i}",
                canonical_url=f"https://e/x{i}",
                listing_url=f"https://e/x{i}",
            )
            s.add(ref)
            s.flush()
            job = ScrapeJob(
                portal_uid=portal.id,
                source_listing_ref_uid=ref.id,
                driver="json_api",
                status="queued",
                kind=kind,
                input_ref="u",
                available_at=_NOW - timedelta(seconds=1),
            )
            s.add(job)
            s.flush()
            ids.append(job.id)
        s.commit()
        return portal.id, ids


def _portal_cfg(concurrency=1, rpm=60):
    class _RL:
        def __init__(self):
            self.concurrency = concurrency
            self.requests_per_minute = rpm

    class _P:
        id = "lever"
        enabled = True

        def __init__(self):
            self.rate_limit = _RL()

    return _P()


def test_postgres_claim_uses_skip_locked():
    sql = str(eligible_remote_query(portal_uid=None, limit=5).compile(dialect=postgresql.dialect()))
    assert "FOR UPDATE SKIP LOCKED" in sql.upper()


def test_dispatch_respects_concurrency(tmp_path):
    sf = _sf()
    now = _NOW
    portal_uid, ids = _seed(sf, 3)
    dispatched = []
    svc = ScrapeDispatchService(
        session_factory=sf,
        clock=lambda: now,
        lease_seconds=600,
        batch_size=50,
        send=lambda jid: dispatched.append(jid),
    )
    svc.dispatch([_portal_cfg(concurrency=1, rpm=60)])
    assert len(dispatched) == 1  # concurrency cap = 1
    with sf() as s:
        in_prog = s.scalars(select(ScrapeJob).where(ScrapeJob.status == "in_progress")).all()
        assert len(in_prog) == 1
        lease = in_prog[0].lease_expires_at
        # SQLite strips timezone; compare naive datetimes
        lease_naive = (
            lease.replace(tzinfo=None) if hasattr(lease, "tzinfo") and lease.tzinfo else lease
        )
        assert lease_naive == (now + timedelta(seconds=600)).replace(tzinfo=None)


def test_reclaim_expired_lease(tmp_path):
    sf = _sf()
    now = _NOW
    portal_uid, ids = _seed(sf, 1)
    with sf() as s:
        job = s.get(ScrapeJob, ids[0])
        job.status = "in_progress"
        job.lease_expires_at = now - timedelta(seconds=1)
        s.commit()
    dispatched = []
    svc = ScrapeDispatchService(
        session_factory=sf,
        clock=lambda: now,
        lease_seconds=600,
        batch_size=50,
        send=lambda jid: dispatched.append(jid),
    )
    svc.dispatch([_portal_cfg(concurrency=1, rpm=60)])
    # reclaimed → queued → re-dispatched
    assert len(dispatched) == 1


def test_remote_dispatch_logs_under_portal_domain(log_records):
    """Per-portal remote dispatch lines belong in the portal folder.

    ``_dispatch_remote`` runs inside a per-portal loop and already tags its
    lines with ``portal_id=portal.id``; those must route to
    ``ingestion/<portal_id>`` rather than ``ingestion/general``.
    """
    sf = _sf()
    _seed(sf, 3)
    svc = ScrapeDispatchService(
        session_factory=sf,
        clock=lambda: _NOW,
        lease_seconds=600,
        batch_size=50,
        send=lambda jid: None,
    )
    svc.dispatch([_portal_cfg(concurrency=1, rpm=60)])

    remote_logs = [
        r
        for r in log_records
        if r.component == "ingestion" and r.message == "remote batch dispatched"
    ]
    assert remote_logs, "expected a remote-batch-dispatched log line"
    assert all(r.domain == "lever" for r in remote_logs)


def test_spool_dispatch_stays_general_domain(log_records):
    """Spool dispatch is cross-portal (ungated) and must remain in the general folder."""
    sf = _sf()
    _seed(sf, 2, kind="spool")
    svc = ScrapeDispatchService(
        session_factory=sf,
        clock=lambda: _NOW,
        lease_seconds=600,
        batch_size=50,
        send=lambda jid: None,
    )
    svc.dispatch([_portal_cfg(concurrency=1, rpm=60)])

    spool_logs = [r for r in log_records if r.message == "spool batch dispatched"]
    assert spool_logs, "expected a spool-batch-dispatched log line"
    assert all(r.component == "ingestion" and r.domain == "general" for r in spool_logs)


def test_spool_jobs_are_ungated(tmp_path):
    sf = _sf()
    now = _NOW
    portal_uid, ids = _seed(sf, 5, kind="spool")
    dispatched = []
    svc = ScrapeDispatchService(
        session_factory=sf,
        clock=lambda: now,
        lease_seconds=600,
        batch_size=50,
        send=lambda jid: dispatched.append(jid),
    )
    svc.dispatch([_portal_cfg(concurrency=1, rpm=60)])
    assert len(dispatched) == 5  # spool ignores per-portal concurrency


def test_queue_drains_one_job_at_a_time_as_jobs_finish():
    sf = _sf()
    _seed(sf, 3)
    now = _NOW
    dispatched = []
    svc = ScrapeDispatchService(session_factory=sf, send=dispatched.append, clock=lambda: now)
    portal = _portal_cfg(concurrency=1, rpm=60)

    svc.dispatch([portal])
    assert svc.dispatch_portal(portal) == 0  # the first job is still running

    for _ in range(2):
        with sf() as s:
            s.get(ScrapeJob, dispatched[-1]).status = "completed"
            s.commit()
        assert svc.dispatch_portal(portal) == 0  # within the request spacing
        now += timedelta(seconds=1)
        assert svc.dispatch_portal(portal) == 1

    assert len(set(dispatched)) == 3


def test_disabling_a_portal_stops_its_queue():
    sf = _sf()
    _seed(sf, 2)
    portal = _portal_cfg()
    portal.enabled = False
    dispatched = []
    svc = ScrapeDispatchService(session_factory=sf, send=dispatched.append, clock=lambda: _NOW)

    assert svc.dispatch_portal(portal) == 0
    assert svc.dispatch([portal]) == 0
    assert dispatched == []


def test_idle_dispatch_tick_logs_nothing(log_records):
    ScrapeDispatchService(session_factory=_sf(), send=lambda _: None).dispatch([])
    assert log_records == []


def test_due_times_are_compared_with_a_time_zone():
    """Postgres would read a naive time in its own zone and shift every lease."""
    sf = _sf()
    _seed(sf, 1)
    compared = []

    @event.listens_for(sf, "do_orm_execute")
    def _record(state):
        params = state.statement.compile().params.values()
        compared.extend(p for p in params if isinstance(p, datetime))

    ScrapeDispatchService(session_factory=sf, clock=lambda: _NOW, send=lambda _: None).dispatch(
        [_portal_cfg()]
    )

    assert compared
    assert all(value.tzinfo is not None for value in compared)


def test_follow_ups_of_a_concurrent_batch_wait_for_its_whole_cooldown():
    sf = _sf()
    _seed(sf, 8)
    clock = [_NOW]
    dispatched = []
    svc = ScrapeDispatchService(session_factory=sf, clock=lambda: clock[0], send=dispatched.append)
    portal = _portal_cfg(concurrency=4, rpm=60)
    svc.dispatch_portal(portal)
    with sf() as s:
        for jid in dispatched:
            s.get(ScrapeJob, jid).status = "succeeded"
        s.commit()
    clock[0] += timedelta(seconds=1)

    delay = svc.seconds_until_next_release(portal)
    clock[0] += timedelta(seconds=delay)

    assert delay == 3.0
    assert svc.dispatch_portal(portal) == 4


def test_follow_up_waits_at_least_the_request_spacing():
    sf = _sf()
    _seed(sf, 1)
    svc = ScrapeDispatchService(session_factory=sf, clock=lambda: _NOW, send=lambda _: None)
    assert svc.seconds_until_next_release(_portal_cfg(rpm=120)) == 0.5
