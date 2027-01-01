from __future__ import annotations

import pytest

from opencareerbazaar_matching import (
    JobDoc,
    MatchPredictor,
    ProfileDoc,
    RidgeMatchTrainer,
    TrainingExample,
    evaluate_mae,
)
from opencareerbazaar_matching.training import InsufficientTrainingDataError

from tests._split_helpers import deterministic_ids as _ids

_PROFILE = ProfileDoc(skills=["python", "sql"], years_experience=5.0)


def _job(cluster_id: str, title: str, description: str) -> JobDoc:
    return JobDoc(cluster_id=cluster_id, title=title, description=description)


def _filler_examples() -> list[TrainingExample]:
    train_ids = _ids("filler-train", 8, holdout=False)
    hold_ids = _ids("filler-hold", 3, holdout=True)
    examples: list[TrainingExample] = []
    words = [
        "python backend fastapi services",
        "react frontend typescript components",
        "data pipeline airflow warehouse",
        "kubernetes infrastructure terraform ops",
        "machine learning models pytorch",
        "product design figma research",
        "sales enablement crm outreach",
        "finance accounting ledger audit",
        "security compliance audit controls",
        "mobile android kotlin app",
        "golang microservices grpc mesh",
    ]
    for index, cluster_id in enumerate([*train_ids, *hold_ids]):
        examples.append(
            TrainingExample(
                job=_job(cluster_id, f"Role {index}", words[index % len(words)]),
                label=0.1 + 0.05 * index,
            )
        )
    return examples


def test_holdout_metrics_are_reproducible() -> None:
    examples = _filler_examples()
    trainer = RidgeMatchTrainer()
    first = trainer.train(_PROFILE, examples)
    second = trainer.train(_PROFILE, examples)
    assert first.holdout_mae == second.holdout_mae
    assert first.holdout_r2 == second.holdout_r2
    assert first.n_holdout > 0 and first.n_train > 0


def test_empty_holdout_side_raises() -> None:
    # All cluster_ids forced into the train side -> no holdout.
    ids = _ids("train-only", 5, holdout=False)
    examples = [
        TrainingExample(job=_job(cid, "Role", "python backend services"), label=0.3)
        for cid in ids
    ]
    with pytest.raises(InsufficientTrainingDataError):
        RidgeMatchTrainer().train(_PROFILE, examples)


def test_feedback_label_moves_the_fit() -> None:
    # Two identical jobs with conflicting labels, both forced into the train side.
    conflict_ids = _ids("conflict", 2, holdout=False)
    shared_title = "Staff Platform Engineer"
    shared_description = "identical distinctive posting about platform reliability tooling"

    def build(is_feedback: bool) -> list[TrainingExample]:
        examples = _filler_examples()
        examples.append(
            TrainingExample(job=_job(conflict_ids[0], shared_title, shared_description), label=0.0)
        )
        examples.append(
            TrainingExample(
                job=_job(conflict_ids[1], shared_title, shared_description),
                label=1.0,
                is_feedback=is_feedback,
            )
        )
        return examples

    trainer = RidgeMatchTrainer(feedback_sample_weight=5.0)
    probe = _job("probe", shared_title, shared_description)

    baseline = trainer.train(_PROFILE, build(is_feedback=False))
    weighted = trainer.train(_PROFILE, build(is_feedback=True))

    baseline_score = float(MatchPredictor(baseline.pipeline).predict(probe).score)
    weighted_score = float(MatchPredictor(weighted.pipeline).predict(probe).score)

    # Upweighting the label-1.0 feedback example pulls the shared prediction up.
    assert weighted_score > baseline_score


def test_result_exposes_the_holdout_examples() -> None:
    examples = _filler_examples()
    result = RidgeMatchTrainer().train(_PROFILE, examples)

    hold_ids = {example.job.cluster_id for example in result.holdout}
    assert len(result.holdout) == result.n_holdout
    # Exactly the ids forced onto the holdout side of the deterministic split.
    assert hold_ids == set(_ids("filler-hold", 3, holdout=True))


def test_evaluate_mae_matches_the_trainer_holdout_mae() -> None:
    # The pipeline scored on its own holdout reproduces the reported holdout MAE.
    examples = _filler_examples()
    result = RidgeMatchTrainer().train(_PROFILE, examples)

    assert evaluate_mae(result.pipeline, result.holdout) == pytest.approx(
        result.holdout_mae
    )


def test_evaluate_mae_rejects_empty_examples() -> None:
    examples = _filler_examples()
    result = RidgeMatchTrainer().train(_PROFILE, examples)
    with pytest.raises(InsufficientTrainingDataError):
        evaluate_mae(result.pipeline, [])
