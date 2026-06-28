"""enhance_version: single-call gap-fill, then hand off to dedup."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from _support import configure_sqlite_savepoints

from app.db.base import Base
from app.models import canonical, cluster as cluster_models, ingestion as ing
from jobfitengine_deduplication.enums import DedupJobStatus
from jobfitengine_llm_gateway import DeterministicFakeCompletionClient
from jobfitengine_normalization.enums import NormalizationStatus


def _config_path() -> Path:
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "config" / "portals.example.yml"
        if candidate.exists():
            return candidate
    raise RuntimeError("config/portals.example.yml not found")


CONFIG_PATH = _config_path()


@pytest.fixture()
def session(tmp_path):
    eng = configure_sqlite_savepoints(create_engine(f"sqlite:///{tmp_path}/db.sqlite"))
    Base.metadata.create_all(eng)
    Local = sessionmaker(eng)
    yield Local
    eng.dispose()


def _seed_version(session_factory, *, portal_id: str, seniority=None) -> uuid.UUID:
    with session_factory() as s:
        company = canonical.Company(name_canonical="acme", display_name="Acme")
        s.add(company)
        s.flush()
        portal = ing.IngestionPortal(portal_id=portal_id, name=portal_id)
        s.add(portal)
        s.flush()
        job = canonical.Job(
            company_id=company.id, portal_uid=portal.id, external_id="x",
            canonical_url="https://x", source_listing_ref_uid=uuid.uuid4(),
            first_seen_at=datetime.now(tz=timezone.utc),
            last_seen_at=datetime.now(tz=timezone.utc),
        )
        s.add(job)
        s.flush()
        version = canonical.JobVersion(
            job_id=job.id, content_hash="sha256:x", normalizer_version="0.1.0",
            normalization_status=NormalizationStatus.COMPLETED,
            normalized_at=datetime.now(tz=timezone.utc),
            title="Senior Engineer", description_markdown="md",
            description_plain="Lead the backend team.", source_url="https://x",
            seniority=seniority, fingerprint_hash="fp", fingerprint_loose="fpl",
        )
        s.add(version)
        s.flush()
        s.add(ing.EnhancerJob(job_version_id=version.id))
        s.commit()
        return version.id


def test_fills_gap_and_enqueues_dedup(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et, "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"seniority": "senior"})
        ),
    )
    version_id = _seed_version(session, portal_id="lever-palantir")

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup_task=False,
    )

    with session() as s:
        v = s.get(canonical.JobVersion, version_id)
        assert v.seniority is not None and v.seniority.value == "senior"
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "completed"
        dj = s.scalars(select(cluster_models.DedupJob)).one()
        assert dj.status == DedupJobStatus.PENDING


def test_enhancement_applied_logs_under_portal_domain(session, monkeypatch, log_records):
    """The success log carries a resolved portal id, so it belongs in the portal folder.

    ``normalization_tasks`` already logs per-portal; enhancement must match that
    and route ``enhancement applied`` to ``normalization/<portal_id>`` rather
    than ``normalization/general``.
    """
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et, "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"seniority": "senior"})
        ),
    )
    version_id = _seed_version(session, portal_id="lever-palantir")

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup_task=False,
    )

    applied = [r for r in log_records if r.message == "enhancement applied"]
    assert applied, "expected an 'enhancement applied' log line"
    assert all(
        r.component == "normalization" and r.domain == "lever-palantir" for r in applied
    )


def test_no_enhancement_config_skips_but_still_creates_dedup(session, monkeypatch):
    import app.workers.enhancement_tasks as et
    # portal not present in the example config -> no enhancement block.
    version_id = _seed_version(session, portal_id="portal-without-config")

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup_task=False,
    )

    with session() as s:
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "skipped"
        assert s.scalars(select(cluster_models.DedupJob)).one() is not None


def test_permanent_llm_failure_leaves_gap_null_but_still_dedups(session, monkeypatch):
    import app.workers.enhancement_tasks as et
    from jobfitengine_llm_gateway import CompletionError

    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("bad request", provider_status=400)

    monkeypatch.setattr(et, "_build_completion_client", lambda: _Boom())
    version_id = _seed_version(session, portal_id="lever-palantir")

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup_task=False,
    )

    with session() as s:
        v = s.get(canonical.JobVersion, version_id)
        assert v.seniority is None  # gap not filled
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "completed"  # permanent LLM failure is non-fatal
        assert s.scalars(select(cluster_models.DedupJob)).one() is not None


def test_coercion_error_records_error_without_marking_partial(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    # The model returns an uncoercible enum value: it must be recorded in
    # extraction_errors but must NOT relabel an otherwise-complete version as
    # partial (``partial`` is a normalization-completeness signal).
    monkeypatch.setattr(
        et, "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"seniority": "wizard"})
        ),
    )
    version_id = _seed_version(session, portal_id="lever-palantir")

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup_task=False,
    )

    with session() as s:
        v = s.get(canonical.JobVersion, version_id)
        assert v.seniority is None  # uncoercible value stays NULL
        assert v.partial is False  # enhancement error must not mark partial
        errors = v.extraction_errors or []
        assert any(e.get("field") == "seniority" for e in errors)


def test_missing_target_marks_failed_no_retry_no_dedup(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et, "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response="{}"),
    )
    # An EnhancerJob whose JobVersion (and job/portal) never existed: a permanent
    # condition. The callable returns normally (no Celery autoretry), marks the
    # row failed, and does NOT hand off to dedup.
    version_id = uuid.uuid4()
    with session() as s:
        s.add(ing.EnhancerJob(job_version_id=version_id))
        s.commit()

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup_task=False,
    )

    with session() as s:
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "failed"
        assert enh.last_error
        assert s.scalars(select(cluster_models.DedupJob)).all() == []


def test_transient_llm_failure_marks_failed_and_reraises(session, monkeypatch):
    import app.workers.enhancement_tasks as et
    from jobfitengine_llm_gateway import CompletionError

    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("upstream down", provider_status=503)

    monkeypatch.setattr(et, "_build_completion_client", lambda: _Boom())
    version_id = _seed_version(session, portal_id="lever-palantir")

    # A transient gateway failure must propagate so Celery autoretries; the row
    # is marked failed and dedup is NOT triggered.
    with pytest.raises(CompletionError):
        et.enhance_version_callable(
            job_version_id=str(version_id), session_factory=session,
            config_path=CONFIG_PATH, enqueue_dedup_task=False,
        )

    with session() as s:
        v = s.get(canonical.JobVersion, version_id)
        assert v.seniority is None
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "failed"
        assert s.scalars(select(cluster_models.DedupJob)).all() == []


def test_malformed_config_block_marks_failed_no_retry_no_dedup(session, monkeypatch, tmp_path):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et, "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response="{}"),
    )
    version_id = _seed_version(session, portal_id="lever-palantir")

    # A malformed enhancement block (unknown field) is a permanent config error:
    # the callable returns normally (no Celery autoretry), marks the row failed,
    # and does NOT hand off to dedup.
    bad_cfg = tmp_path / "portals.yml"
    bad_cfg.write_text(
        "portals:\n"
        "  - id: lever-palantir\n"
        "    enhancement:\n"
        "      prompt_key: enhancement/default\n"
        "      fields: [not_a_real_field]\n",
        encoding="utf-8",
    )

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=bad_cfg, enqueue_dedup_task=False,
    )

    with session() as s:
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "failed"
        assert enh.last_error
        assert s.scalars(select(cluster_models.DedupJob)).all() == []


def test_missing_config_file_marks_failed_no_retry_no_dedup(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et, "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response="{}"),
    )
    version_id = _seed_version(session, portal_id="lever-palantir")

    # A missing portals config FILE is permanent: the callable returns normally
    # (no exception -> Celery does not autoretry), marks the row failed, and does
    # NOT hand off to dedup.
    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path="/nonexistent/portals.yml", enqueue_dedup_task=False,
    )

    with session() as s:
        enh = s.scalars(select(ing.EnhancerJob)).one()
        assert enh.status == "failed"
        assert enh.last_error
        assert s.scalars(select(cluster_models.DedupJob)).all() == []


def test_handoff_resets_existing_failed_dedup_job(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et, "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"seniority": "senior"})
        ),
    )
    version_id = _seed_version(session, portal_id="lever-palantir")
    with session() as s:
        s.add(
            cluster_models.DedupJob(
                job_version_id=version_id,
                status=DedupJobStatus.FAILED,
                last_error="boom",
                enqueued_at=datetime.now(tz=timezone.utc),
                processed_at=datetime.now(tz=timezone.utc),
            )
        )
        s.commit()

    et.enhance_version_callable(
        job_version_id=str(version_id), session_factory=session,
        config_path=CONFIG_PATH, enqueue_dedup_task=False,
    )

    with session() as s:
        # Reset in place — still exactly one row, back to PENDING, error cleared.
        dj = s.scalars(select(cluster_models.DedupJob)).one()
        assert dj.status == DedupJobStatus.PENDING
        assert dj.last_error is None
        assert dj.processed_at is None
