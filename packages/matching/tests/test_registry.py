from __future__ import annotations

from pathlib import Path

import pytest

from opencareerbazaar_matching import (
    JobDoc,
    MatchPredictor,
    ProfileDoc,
    RidgeMatchTrainer,
    TrainingExample,
    load_pipeline,
    log_training_result,
)

from tests._split_helpers import deterministic_ids as _ids

_PROFILE = ProfileDoc(skills=["python", "sql"], years_experience=5.0)


def _examples() -> list[TrainingExample]:
    ids = [*_ids("train", 8, holdout=False), *_ids("hold", 3, holdout=True)]
    words = [
        "python backend fastapi services",
        "react frontend typescript components",
        "data pipeline airflow warehouse",
        "kubernetes infrastructure terraform ops",
        "machine learning models pytorch",
        "golang microservices grpc mesh",
    ]
    return [
        TrainingExample(
            job=JobDoc(cluster_id=cid, title=f"Role {i}", description=words[i % len(words)]),
            label=0.1 + 0.05 * i,
            is_feedback=(i % 4 == 0),
        )
        for i, cid in enumerate(ids)
    ]


def test_log_and_load_round_trip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Production uses the Postgres-backed MLflow service (M29-T1); this unit test
    # exercises the log/load round-trip against a tmp file store, which MLflow 3
    # gates behind an explicit opt-in.
    monkeypatch.setenv("MLFLOW_ALLOW_FILE_STORE", "true")
    tracking_uri = (tmp_path / "mlruns").as_uri()
    result = RidgeMatchTrainer().train(_PROFILE, _examples())

    logged = log_training_result(
        result,
        extractor_name="tfidf_structured_v1",
        label_count=result.n_train + result.n_holdout,
        feedback_label_count=2,
        tracking_uri=tracking_uri,
    )
    assert logged.run_id
    assert logged.model_uri.startswith(f"runs:/{logged.run_id}/")

    loaded = load_pipeline(logged.model_uri, tracking_uri=tracking_uri)

    probe = JobDoc(
        cluster_id="probe", title="Backend Engineer", description="python fastapi services"
    )
    original = MatchPredictor(result.pipeline).predict(probe)
    restored = MatchPredictor(loaded).predict(probe)
    assert restored.score == original.score
    assert restored.subscores == original.subscores
