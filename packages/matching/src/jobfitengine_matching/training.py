"""Per-profile ridge training with a deterministic holdout split.

:class:`RidgeMatchTrainer` fits :class:`TfidfStructuredExtractor` + ``Ridge`` on
a profile's labelled jobs and reports held-out MAE / R². The holdout membership
is a pure function of ``cluster_id`` (hashed), so the same labels always split
the same way — the metrics are reproducible run-to-run without a random seed
and independent of example ordering.

Feedback labels (👍 / 👎 / dismiss) carry a higher ``sample_weight`` than the
bootstrap LLM labels so the fit moves toward observed user judgments; the
weight is injected by the caller (``MATCHING_FEEDBACK_SAMPLE_WEIGHT``).
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, r2_score

from .contracts import JobDoc, ProfileDoc
from .features import TfidfStructuredExtractor
from .inference import MatchPipeline

_HASH_RESOLUTION = 0xFFFFFFFF


class InsufficientTrainingDataError(ValueError):
    """Raised when the holdout split leaves the train or holdout side empty."""


@dataclass(frozen=True)
class TrainingExample:
    """One labelled job for training. ``label`` is the target fit in ``[0, 1]``."""

    job: JobDoc
    label: float
    is_feedback: bool = False


@dataclass(frozen=True)
class TrainingResult:
    """A fitted pipeline plus its held-out quality metrics.

    ``holdout`` carries the examples the metrics were computed on, so a caller
    can evaluate a competing pipeline (the incumbent model in the M29 quality
    gate) on exactly the same holdout via :func:`evaluate_mae`.
    """

    pipeline: MatchPipeline
    holdout_mae: float
    holdout_r2: float
    n_train: int
    n_holdout: int
    holdout: tuple[TrainingExample, ...] = ()
    weights: dict[str, float] = field(default_factory=dict)


def _holdout_bucket(cluster_id: str) -> float:
    digest = hashlib.sha256(cluster_id.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) / _HASH_RESOLUTION


class RidgeMatchTrainer:
    """Fit a per-profile ridge model over TF-IDF + structured fit-features."""

    def __init__(
        self,
        *,
        alpha: float = 1.0,
        feedback_sample_weight: float = 5.0,
        holdout_fraction: float = 0.2,
    ) -> None:
        self._alpha = alpha
        self._feedback_sample_weight = feedback_sample_weight
        self._holdout_fraction = holdout_fraction

    def train(
        self, profile: ProfileDoc, examples: Sequence[TrainingExample]
    ) -> TrainingResult:
        train, holdout = self._split(examples)
        if not train or not holdout:
            raise InsufficientTrainingDataError(
                "deterministic holdout split left an empty side "
                f"(train={len(train)}, holdout={len(holdout)})"
            )

        extractor = TfidfStructuredExtractor()
        extractor.fit(profile, [example.job for example in train])

        x_train = extractor.transform([example.job for example in train])
        y_train = np.array([example.label for example in train], dtype=float)
        sample_weight = np.array(
            [
                self._feedback_sample_weight if example.is_feedback else 1.0
                for example in train
            ],
            dtype=float,
        )

        model = Ridge(alpha=self._alpha)
        model.fit(x_train, y_train, sample_weight=sample_weight)

        x_holdout = extractor.transform([example.job for example in holdout])
        y_holdout = np.array([example.label for example in holdout], dtype=float)
        predictions = model.predict(x_holdout)

        pipeline = MatchPipeline(profile=profile, extractor=extractor, model=model)
        return TrainingResult(
            pipeline=pipeline,
            holdout_mae=float(mean_absolute_error(y_holdout, predictions)),
            holdout_r2=float(r2_score(y_holdout, predictions)),
            n_train=len(train),
            n_holdout=len(holdout),
            holdout=tuple(holdout),
            weights={
                "alpha": self._alpha,
                "feedback_sample_weight": self._feedback_sample_weight,
                "holdout_fraction": self._holdout_fraction,
            },
        )

    def _split(
        self, examples: Sequence[TrainingExample]
    ) -> tuple[list[TrainingExample], list[TrainingExample]]:
        train: list[TrainingExample] = []
        holdout: list[TrainingExample] = []
        for example in examples:
            if _holdout_bucket(example.job.cluster_id) < self._holdout_fraction:
                holdout.append(example)
            else:
                train.append(example)
        return train, holdout


def evaluate_mae(pipeline: MatchPipeline, examples: Sequence[TrainingExample]) -> float:
    """Mean absolute error of *pipeline*'s raw predictions over *examples*.

    Uses the same unclipped predictions the trainer scores its own holdout
    with, so a candidate's :attr:`TrainingResult.holdout_mae` and an incumbent
    evaluated here are directly comparable (the M29 quality gate).
    """

    if not examples:
        raise InsufficientTrainingDataError("cannot evaluate a pipeline on no examples")
    predictions = pipeline.predict_raw([example.job for example in examples])
    labels = np.array([example.label for example in examples], dtype=float)
    return float(mean_absolute_error(labels, predictions))


__all__ = [
    "InsufficientTrainingDataError",
    "RidgeMatchTrainer",
    "TrainingExample",
    "TrainingResult",
    "evaluate_mae",
]
