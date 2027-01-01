"""enhance_cluster: terminal single-call gap-fill on merged clusters (M21)."""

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
from app.models import cluster as cluster_models, enhancement as enh_models
from app.models.canonical import Job, Company
from app.models.ingestion import IngestionPortal, SourceListingRef
from opencareerbazaar_deduplication import MatchReason
from opencareerbazaar_llm_gateway import DeterministicFakeCompletionClient
from opencareerbazaar_shared.enums import CefrLevel, LanguageRequirement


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


def _seed_cluster(
    session_factory, *, seniority=None, with_outbox: bool = True, portal_id: str = "test-portal"
) -> uuid.UUID:
    with session_factory() as s:
        # Create portal
        portal = IngestionPortal(
            portal_id=portal_id,
            name=portal_id.title(),
            enabled=True,
        )
        s.add(portal)
        s.flush()

        # Create company
        company = Company(
            id=uuid.uuid4(),
            name_canonical="test-company",
            display_name="Test Company",
        )
        s.add(company)
        s.flush()

        # Create source listing ref
        src_ref = SourceListingRef(
            id=uuid.uuid4(),
            portal_uid=portal.id,
            external_id="test-id",
            canonical_url="https://example.com/job/1",
            listing_url="https://example.com/job/1",
        )
        s.add(src_ref)
        s.flush()

        # Create cluster
        cluster = cluster_models.JobCluster(
            match_reason=MatchReason.SINGLETON,
            merge_strategy="recency-fill-v1",
            fingerprint_strict=None,
            fingerprint_loose="sha256:abc",
            member_count=1,
            merged_at=datetime.now(tz=timezone.utc),
            title="Senior Engineer",
            description_markdown="md",
            description_plain="Lead the backend team.",
            seniority=seniority,
        )
        s.add(cluster)
        s.flush()

        # Create job and associate with cluster
        job = Job(
            company_id=company.id,
            portal_uid=portal.id,
            external_id="test-id",
            canonical_url="https://example.com/job/1",
            source_listing_ref_uid=src_ref.id,
            cluster_id=cluster.id,
        )
        s.add(job)

        if with_outbox:
            s.add(enh_models.EnhancerJob(cluster_id=cluster.id))
        s.commit()
        return cluster.id


def test_fills_gap_and_completes(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"seniority": "senior"})
        ),
    )
    cluster_id = _seed_cluster(session, portal_id="lever-palantir")

    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path=CONFIG_PATH,
    )

    with session() as s:
        c = s.get(cluster_models.JobCluster, cluster_id)
        assert c.seniority is not None and c.seniority.value == "senior"
        assert c.enhanced_at is not None
        assert c.enhancer_version == et.ENHANCER_VERSION
        enh = s.scalars(select(enh_models.EnhancerJob)).one()
        assert enh.status == "completed"


def test_stated_languages_are_saved_as_rows_and_not_asked_again(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    client = DeterministicFakeCompletionClient(
        default_response=json.dumps(
            {
                "languages": [
                    {"language": "en", "level": "C1", "requirement": "required"},
                    {"language": "German", "level": None, "requirement": "preferred"},
                ]
            }
        )
    )
    monkeypatch.setattr(et, "_build_completion_client", lambda: client)
    cluster_id = _seed_cluster(session, portal_id="lever-palantir")

    for _ in range(2):
        et.enhance_cluster_callable(
            cluster_id=str(cluster_id),
            session_factory=session,
            config_path=CONFIG_PATH,
        )

    with session() as s:
        rows = s.get(cluster_models.JobCluster, cluster_id).languages
        assert {(r.language_iso639_1, r.level, r.requirement) for r in rows} == {
            ("en", CefrLevel.C1, LanguageRequirement.REQUIRED),
            ("de", None, LanguageRequirement.PREFERRED),
        }


def test_prefilled_field_is_not_overwritten(session, monkeypatch):
    import app.workers.enhancement_tasks as et
    from opencareerbazaar_shared.enums import Seniority

    monkeypatch.setattr(
        et,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"seniority": "junior"})
        ),
    )
    cluster_id = _seed_cluster(session, seniority=Seniority.SENIOR, portal_id="lever-palantir")

    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path=CONFIG_PATH,
    )

    with session() as s:
        c = s.get(cluster_models.JobCluster, cluster_id)
        assert c.seniority == Seniority.SENIOR  # merge output wins over the LLM


def test_stored_bound_outside_the_configured_fields_still_limits_a_range(
    session, monkeypatch, tmp_path
):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"salary_min": 60000, "seniority": "senior"})
        ),
    )
    cluster_id = _seed_cluster(session)
    with session() as s:
        s.get(cluster_models.JobCluster, cluster_id).salary_max = 50000
        s.commit()
    cfg = tmp_path / "portals.yml"
    cfg.write_text(
        "portals:\n"
        "  - id: test-portal\n"
        "    enhancement:\n"
        "      prompt_key: enhancement/default\n"
        "      fields: [salary_min, seniority]\n"
    )

    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path=cfg,
    )

    with session() as s:
        cluster = s.get(cluster_models.JobCluster, cluster_id)
        assert cluster.salary_min is None
        assert cluster.salary_max == 50000
        assert cluster.seniority is not None


def test_no_enhancement_config_skips(session, monkeypatch, tmp_path):
    import app.workers.enhancement_tasks as et

    cluster_id = _seed_cluster(session)
    cfg = tmp_path / "portals.yml"
    # Portal exists but has no enhancement block
    cfg.write_text(
        "portals:\n  - id: test-portal\n    name: Test Portal\n",
        encoding="utf-8",
    )

    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path=cfg,
    )

    with session() as s:
        enh = s.scalars(select(enh_models.EnhancerJob)).one()
        assert enh.status == "skipped"


def test_permanent_llm_failure_leaves_gap_null_but_completes(session, monkeypatch):
    import app.workers.enhancement_tasks as et
    from opencareerbazaar_llm_gateway import CompletionError

    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("bad request", provider_status=400)

    monkeypatch.setattr(et, "_build_completion_client", lambda: _Boom())
    cluster_id = _seed_cluster(session, portal_id="lever-palantir")

    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path=CONFIG_PATH,
    )

    with session() as s:
        c = s.get(cluster_models.JobCluster, cluster_id)
        assert c.seniority is None  # gap not filled
        enh = s.scalars(select(enh_models.EnhancerJob)).one()
        assert enh.status == "completed"  # permanent LLM failure is non-fatal


def test_coercion_error_recorded_in_enhancement_metadata(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"seniority": "wizard"})
        ),
    )
    cluster_id = _seed_cluster(session, portal_id="lever-palantir")

    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path=CONFIG_PATH,
    )

    with session() as s:
        c = s.get(cluster_models.JobCluster, cluster_id)
        assert c.seniority is None  # uncoercible value stays NULL
        errors = (c.enhancement_metadata or {}).get("_errors", [])
        assert any(e.get("field") == "seniority" for e in errors)


def test_missing_cluster_marks_failed_no_retry(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response="{}"),
    )
    # An EnhancerJob whose cluster never existed: a permanent condition. The
    # callable returns normally (no Celery autoretry) and marks the row failed.
    cluster_id = uuid.uuid4()
    with session() as s:
        s.add(enh_models.EnhancerJob(cluster_id=cluster_id))
        s.commit()

    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path=CONFIG_PATH,
    )

    with session() as s:
        enh = s.scalars(select(enh_models.EnhancerJob)).one()
        assert enh.status == "failed"
        assert enh.last_error


def test_transient_llm_failure_marks_failed_and_reraises(session, monkeypatch):
    import app.workers.enhancement_tasks as et
    from opencareerbazaar_llm_gateway import CompletionError

    class _Boom(DeterministicFakeCompletionClient):
        def complete_text(self, **_kw):
            raise CompletionError("upstream down", provider_status=503)

    monkeypatch.setattr(et, "_build_completion_client", lambda: _Boom())
    cluster_id = _seed_cluster(session, portal_id="lever-palantir")

    # A transient gateway failure must propagate so Celery autoretries.
    with pytest.raises(CompletionError):
        et.enhance_cluster_callable(
            cluster_id=str(cluster_id),
            session_factory=session,
            config_path=CONFIG_PATH,
        )

    with session() as s:
        c = s.get(cluster_models.JobCluster, cluster_id)
        assert c.seniority is None
        enh = s.scalars(select(enh_models.EnhancerJob)).one()
        assert enh.status == "failed"


def test_malformed_config_block_marks_failed_no_retry(session, monkeypatch, tmp_path):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response="{}"),
    )
    cluster_id = _seed_cluster(session)

    # A malformed portal-level enhancement block (unknown field) is a
    # permanent config error: no Celery autoretry, row marked failed.
    bad_cfg = tmp_path / "portals.yml"
    bad_cfg.write_text(
        "portals:\n"
        "  - id: test-portal\n"
        "    enhancement:\n"
        "      prompt_key: enhancement/default\n"
        "      fields: [not_a_real_field]\n",
        encoding="utf-8",
    )

    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path=bad_cfg,
    )

    with session() as s:
        enh = s.scalars(select(enh_models.EnhancerJob)).one()
        assert enh.status == "failed"
        assert enh.last_error


def test_missing_config_file_marks_failed_no_retry(session, monkeypatch):
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response="{}"),
    )
    cluster_id = _seed_cluster(session, portal_id="test-portal")

    # A missing portals config FILE is permanent: the callable returns normally
    # (no exception -> Celery does not autoretry) and marks the row failed.
    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path="/nonexistent/portals.yml",
    )

    with session() as s:
        enh = s.scalars(select(enh_models.EnhancerJob)).one()
        assert enh.status == "failed"
        assert enh.last_error


def test_enhancement_logs_under_enhancement_component(session, monkeypatch, log_records):
    """Enhancement is its own pipeline stage since M21 and logs under the
    'enhancement' component; clusters span portals, so the domain is general."""
    import app.workers.enhancement_tasks as et

    monkeypatch.setattr(
        et,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(
            default_response=json.dumps({"seniority": "senior"})
        ),
    )
    cluster_id = _seed_cluster(session, portal_id="lever-palantir")

    et.enhance_cluster_callable(
        cluster_id=str(cluster_id),
        session_factory=session,
        config_path=CONFIG_PATH,
    )

    applied = [r for r in log_records if r.message == "enhancement applied"]
    assert applied, "expected an 'enhancement applied' log line"
    assert all(r.component == "enhancement" and r.domain == "general" for r in applied)
