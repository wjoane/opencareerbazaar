"""End-to-end M28-T4 test locking the match-feedback contract.

Builds on the M27 pipeline (dispatch tick -> ``score_match`` worker) but drives
the M28 user-facing surface — the ``GET /profiles/{id}/matches`` list and the
``POST /profiles/{id}/matches/{cluster_id}/feedback`` endpoints — through a real
authenticated ``TestClient`` wired to a freshly migrated throwaway Postgres db.
The four feedback invariants asserted here:

1. Feedback ``down`` pins the score to ``0.000``/``feedback`` and re-running
   ``score_match`` for the pair never overwrites it (the worker's feedback guard).
2. A ``dismissed`` row is hidden from the matches list but its ``0.000`` score
   row survives in ``match_scores`` and re-surfaces with ``include_dismissed``.
3. A dispatch tick after feedback creates no duplicate ``match_scoring_jobs`` row
   for an already-scored pair (the ``NOT EXISTS match_scores`` + ``ON CONFLICT``
   dedup), proven by resetting the watermark so the tick re-evaluates the pairs.
4. Clearing feedback (``{"feedback": null}``) restores the overall recomputed by
   :func:`compute_overall` from the preserved subscores.

Runs inside the dev compose ``api`` container via ``make test-integration``
(gated by ``integration_env_or_skip``); skips cleanly elsewhere.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from _matching_support import (
    ASSESSMENT,
    EXPECTED_SCORE,
    make_cluster,
    make_owned_finalized_profile,
    utcnow,
)

pytestmark = pytest.mark.usefixtures("integration_env_or_skip")

_BASE = "/api/v1/profiles"


@pytest.fixture(scope="module")
def session_factory(throwaway_db) -> sessionmaker[Session]:
    engine = throwaway_db("_matching_feedback_e2e")
    return sessionmaker(bind=engine, future=True, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def client(session_factory: sessionmaker[Session]) -> Iterator[TestClient]:
    """A ``TestClient`` whose ``get_session`` is bound to the throwaway db.

    Only ``get_session`` is overridden; the real ``get_current_user`` runs, so
    the seeded session cookie genuinely exercises per-user ownership scoping. The
    override mirrors the production dependency (commit on success, always close)
    so each request sees a fresh, committed view of the db.
    """
    from app.db.session import get_session
    from app.main import app

    def _override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
            session.commit()
        finally:
            session.close()

    app.dependency_overrides[get_session] = _override_session
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.clear()


def _seed(session_factory: sessionmaker[Session]) -> dict[str, object]:
    """Seed a finalized, sessioned profile and three enhanced clusters.

    One cluster per invariant that mutates feedback (``down`` / ``dismiss`` /
    ``clear``) so the assertions stay independent. Returns the ids and the raw
    session token.
    """
    from app.models.enhancement import EnhancerJob, EnhancerJobStatus

    with session_factory() as s:
        profile_id, token = make_owned_finalized_profile(s, email="fb-e2e@example.com")

        clusters = {
            role: make_cluster(f"{role} backend role")
            for role in ("down", "dismiss", "clear")
        }
        s.add_all(clusters.values())
        s.flush()

        completed = utcnow()
        for cluster in clusters.values():
            s.add(
                EnhancerJob(
                    cluster_id=cluster.id,
                    status=EnhancerJobStatus.COMPLETED.value,
                    completed_at=completed,
                )
            )
        s.commit()
        return {
            "profile": profile_id,
            "token": token,
            "down": clusters["down"].id,
            "dismiss": clusters["dismiss"].id,
            "clear": clusters["clear"].id,
        }


def _score_all(session_factory: sessionmaker[Session], monkeypatch) -> dict[uuid.UUID, uuid.UUID]:
    """Dispatch + score every seeded pair via the real worker path (fake LLM).

    Returns a ``{cluster_id: outbox_job_id}`` map so an invariant can re-run
    ``score_match`` for a specific already-scored pair.
    """
    import app.workers.matching_tasks as mt
    from app.models.matching import MatchScoringJob
    from opencareerbazaar_llm_gateway import DeterministicFakeCompletionClient

    monkeypatch.setattr(
        mt,
        "_build_completion_client",
        lambda: DeterministicFakeCompletionClient(default_response=ASSESSMENT),
    )

    job_ids = mt.dispatch_match_scoring_callable(session_factory=session_factory)
    for job_id in job_ids:
        mt.score_match_callable(str(job_id), session_factory=session_factory)

    with session_factory() as s:
        return {
            row.cluster_id: row.id
            for row in s.scalars(select(MatchScoringJob)).all()
        }


def _post_feedback(client: TestClient, token: str, profile_id, cluster_id, feedback):
    client.cookies.set("ocb_session", token)
    return client.post(
        f"{_BASE}/{profile_id}/matches/{cluster_id}/feedback",
        json={"feedback": feedback},
    )


def test_feedback_invariants_end_to_end(client, session_factory, monkeypatch) -> None:
    import app.workers.matching_tasks as mt
    from app.models.matching import (
        MatchDispatchState,
        MatchFeedback,
        MatchScore,
        MatchScoreSource,
        MatchScoringJob,
        MatchScoringJobStatus,
    )
    from app.services.matching.weights import build_match_weights
    from opencareerbazaar_matching import MatchSubscores, compute_overall

    ids = _seed(session_factory)
    token = ids["token"]
    profile_id = ids["profile"]
    jobs_by_cluster = _score_all(session_factory, monkeypatch)

    # Baseline: all three pairs scored by the LLM path at the expected overall.
    with session_factory() as s:
        scores = s.scalars(
            select(MatchScore).where(MatchScore.profile_id == profile_id)
        ).all()
        assert len(scores) == 3
        assert all(row.score == EXPECTED_SCORE for row in scores)
        assert all(row.source == MatchScoreSource.LLM for row in scores)

    # --- Invariant 1: feedback `down` is never overwritten by re-scoring. ---
    down_resp = _post_feedback(client, token, profile_id, ids["down"], "down")
    assert down_resp.status_code == 200, down_resp.text
    assert down_resp.json()["score"] == "0.000"
    assert down_resp.json()["source"] == "feedback"

    # Re-run the scoring worker on the same (already-scored) pair.
    mt.score_match_callable(
        str(jobs_by_cluster[ids["down"]]), session_factory=session_factory
    )
    with session_factory() as s:
        row = s.scalars(
            select(MatchScore).where(
                MatchScore.profile_id == profile_id,
                MatchScore.cluster_id == ids["down"],
            )
        ).one()
        assert row.score == Decimal("0.000")
        assert row.source == MatchScoreSource.FEEDBACK
        assert row.feedback == MatchFeedback.DOWN
        # The re-run completes the outbox row as skipped, not a re-score.
        job = s.get(MatchScoringJob, jobs_by_cluster[ids["down"]])
        assert job.status == MatchScoringJobStatus.SKIPPED

    # --- Invariant 2: dismiss hides the row but preserves the 0.0 score. ---
    dismiss_resp = _post_feedback(client, token, profile_id, ids["dismiss"], "dismissed")
    assert dismiss_resp.status_code == 200, dismiss_resp.text

    client.cookies.set("ocb_session", token)
    listed = client.get(f"{_BASE}/{profile_id}/matches").json()
    listed_ids = {item["id"] for item in listed["items"]}
    assert str(ids["dismiss"]) not in listed_ids
    assert str(ids["clear"]) in listed_ids

    with_dismissed = client.get(
        f"{_BASE}/{profile_id}/matches", params={"include_dismissed": "true"}
    ).json()
    assert str(ids["dismiss"]) in {item["id"] for item in with_dismissed["items"]}

    with session_factory() as s:
        dismissed_row = s.scalars(
            select(MatchScore).where(
                MatchScore.profile_id == profile_id,
                MatchScore.cluster_id == ids["dismiss"],
            )
        ).one()
        assert dismissed_row.score == Decimal("0.000")
        assert dismissed_row.feedback == MatchFeedback.DISMISSED

    # --- Invariant 3: a dispatch tick after feedback makes no duplicate rows. ---
    # Reset the watermark so the tick re-evaluates the already-scored clusters;
    # the `NOT EXISTS match_scores` + `ON CONFLICT` dedup must still enqueue none.
    with session_factory() as s:
        state = s.get(MatchDispatchState, 1)
        state.enhancer_watermark = None
        s.commit()

    reticked = mt.dispatch_match_scoring_callable(session_factory=session_factory)
    assert reticked == []
    with session_factory() as s:
        total_jobs = s.execute(
            select(func.count()).select_from(MatchScoringJob)
        ).scalar_one()
        assert total_jobs == 3
        down_jobs = s.execute(
            select(func.count())
            .select_from(MatchScoringJob)
            .where(
                MatchScoringJob.profile_id == profile_id,
                MatchScoringJob.cluster_id == ids["down"],
            )
        ).scalar_one()
        assert down_jobs == 1

    # --- Invariant 4: clearing feedback restores the recomputed overall. ---
    assert (
        _post_feedback(client, token, profile_id, ids["clear"], "down").status_code == 200
    )
    cleared = _post_feedback(client, token, profile_id, ids["clear"], None)
    assert cleared.status_code == 200, cleared.text
    body = cleared.json()
    assert body["feedback"] is None
    assert body["source"] == "llm"
    assert body["score"] == str(EXPECTED_SCORE)

    with session_factory() as s:
        row = s.scalars(
            select(MatchScore).where(
                MatchScore.profile_id == profile_id,
                MatchScore.cluster_id == ids["clear"],
            )
        ).one()
        recomputed = compute_overall(
            MatchSubscores.model_validate(row.subscores), build_match_weights()
        )
        assert row.score == recomputed == EXPECTED_SCORE
        assert row.source == MatchScoreSource.LLM
        assert row.feedback is None
