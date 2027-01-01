from __future__ import annotations

from collections.abc import Sequence
from decimal import Decimal

import numpy as np

from opencareerbazaar_matching import JobDoc, MatchPipeline, MatchPredictor, ProfileDoc


class _FakeExtractor:
    name = "fake"

    def fit(self, profile: ProfileDoc, jobs: Sequence[JobDoc]) -> "_FakeExtractor":
        return self

    def transform(self, jobs: Sequence[JobDoc]) -> np.ndarray:
        return np.zeros((len(jobs), 1))


class _FakeModel:
    def __init__(self, outputs: list[float]) -> None:
        self._outputs = outputs

    def predict(self, features: object) -> np.ndarray:
        return np.array(self._outputs, dtype=float)


def _job(cluster_id: str) -> JobDoc:
    return JobDoc(cluster_id=cluster_id, title="Engineer", description="python services")


def test_predictions_are_clipped_and_quantized() -> None:
    profile = ProfileDoc(skills=["python"])
    pipeline = MatchPipeline(
        profile=profile,
        extractor=_FakeExtractor(),
        model=_FakeModel([1.5, -0.3, 0.4321]),
    )
    predictions = MatchPredictor(pipeline).predict_many(
        [_job("a"), _job("b"), _job("c")]
    )
    assert [p.score for p in predictions] == [
        Decimal("1.000"),
        Decimal("0.000"),
        Decimal("0.432"),
    ]


def test_prediction_exposes_fit_feature_subscores() -> None:
    profile = ProfileDoc(skills=["python", "sql"])
    pipeline = MatchPipeline(
        profile=profile,
        extractor=_FakeExtractor(),
        model=_FakeModel([0.5]),
    )
    job = JobDoc(cluster_id="a", title="Engineer", description="x", skills=["python", "sql"])
    prediction = MatchPredictor(pipeline).predict(job)
    assert set(prediction.subscores) == {
        "skills",
        "experience",
        "languages",
        "location_remote",
        "education",
        "salary_fit",
    }
    assert prediction.subscores["skills"] == 1.0
