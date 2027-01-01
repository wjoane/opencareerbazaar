"""Prediction over a fitted per-profile match pipeline.

:class:`MatchPipeline` is the serializable unit the registry stores: the fixed
profile, the fitted :class:`FeatureExtractor`, and the fitted regressor.
:class:`MatchPredictor` wraps it for scoring — clamping predictions to
``[0, 1]`` and quantizing to three decimals (matching the ``NUMERIC(4,3)``
score column and the LLM path's ``compute_overall`` output).

The predictor also surfaces the six fit-feature values for each scored job.
These are stored as the model row's *subscores*: unlike the LLM path they are
code-computed fit signals, not model judgments (documented caveat, spec §11).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import numpy as np

from .contracts import JobDoc, ProfileDoc
from .features import FeatureExtractor, compute_fit_features

_QUANTUM = Decimal("0.001")


def _quantize_unit(value: float) -> Decimal:
    clipped = max(0.0, min(1.0, float(value)))
    return Decimal(str(clipped)).quantize(_QUANTUM, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class MatchPipeline:
    """A fitted, serializable match pipeline for one profile."""

    profile: ProfileDoc
    extractor: FeatureExtractor
    model: Any

    def predict_raw(self, jobs: Sequence[JobDoc]) -> np.ndarray:
        """Return the regressor's raw (unclipped) predictions for *jobs*."""

        if not jobs:
            return np.empty(0, dtype=float)
        features = self.extractor.transform(jobs)
        return np.asarray(self.model.predict(features), dtype=float)


@dataclass(frozen=True)
class MatchPrediction:
    """A single scored job: overall score plus the six fit-feature subscores."""

    score: Decimal
    subscores: dict[str, float]


class MatchPredictor:
    """Score jobs with a fitted :class:`MatchPipeline`.

    Predictions are clamped to ``[0, 1]`` and quantized to three decimals;
    subscores are the code-computed fit-features for the scored job.
    """

    def __init__(self, pipeline: MatchPipeline) -> None:
        self._pipeline = pipeline

    @property
    def profile(self) -> ProfileDoc:
        return self._pipeline.profile

    def predict(self, job: JobDoc) -> MatchPrediction:
        return self.predict_many([job])[0]

    def predict_many(self, jobs: Sequence[JobDoc]) -> list[MatchPrediction]:
        raw = self._pipeline.predict_raw(jobs)
        return [
            MatchPrediction(
                score=_quantize_unit(raw[index]),
                subscores=compute_fit_features(self._pipeline.profile, job),
            )
            for index, job in enumerate(jobs)
        ]


__all__ = ["MatchPipeline", "MatchPrediction", "MatchPredictor"]
