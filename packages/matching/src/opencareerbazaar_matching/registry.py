"""MLflow logging and loading for fitted match pipelines.

The registry is the boundary between the pure ML layer and the model store.
A :class:`~opencareerbazaar_matching.inference.MatchPipeline` is pickled and logged
as a run artifact together with its training params (extractor name, ridge
alpha, label counts) and held-out metrics (MAE / R²). :func:`load_pipeline`
resolves any ``runs:/…`` artifact URI back to the live object.

``mlflow`` is imported lazily inside each function so importing this package for
scoring/redaction alone does not pull the (heavy) MLflow client into memory.
The app-side ``match_models`` table stores the returned ``model_uri`` per
profile; this module never touches that table.
"""

from __future__ import annotations

import os
import pickle
import tempfile
from dataclasses import dataclass
from typing import cast

from .inference import MatchPipeline
from .training import TrainingResult

_ARTIFACT_DIR = "model"
_ARTIFACT_FILE = "pipeline.pkl"
DEFAULT_EXPERIMENT = "match_models"


@dataclass(frozen=True)
class LoggedModel:
    """The MLflow coordinates of a logged pipeline."""

    run_id: str
    model_uri: str


def log_training_result(
    result: TrainingResult,
    *,
    extractor_name: str,
    label_count: int,
    feedback_label_count: int,
    tracking_uri: str | None = None,
    experiment: str = DEFAULT_EXPERIMENT,
) -> LoggedModel:
    """Log a :class:`TrainingResult` as one MLflow run and return its URIs.

    Params logged: extractor name, ridge alpha, total and feedback label counts.
    Metrics logged: held-out MAE and R². Artifact: the pickled pipeline.
    """

    import mlflow

    if tracking_uri:
        mlflow.set_tracking_uri(tracking_uri)
    mlflow.set_experiment(experiment)

    with mlflow.start_run() as run:
        mlflow.log_params(
            {
                "extractor": extractor_name,
                "alpha": result.weights.get("alpha"),
                "feedback_sample_weight": result.weights.get("feedback_sample_weight"),
                "label_count": label_count,
                "feedback_label_count": feedback_label_count,
                "n_train": result.n_train,
                "n_holdout": result.n_holdout,
            }
        )
        mlflow.log_metrics(
            {"holdout_mae": result.holdout_mae, "holdout_r2": result.holdout_r2}
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            artifact_path = os.path.join(tmp_dir, _ARTIFACT_FILE)
            with open(artifact_path, "wb") as handle:
                pickle.dump(result.pipeline, handle)
            mlflow.log_artifact(artifact_path, artifact_path=_ARTIFACT_DIR)
        run_id = run.info.run_id

    return LoggedModel(
        run_id=run_id,
        model_uri=f"runs:/{run_id}/{_ARTIFACT_DIR}/{_ARTIFACT_FILE}",
    )


def load_pipeline(model_uri: str, *, tracking_uri: str | None = None) -> MatchPipeline:
    """Load a pipeline previously logged by :func:`log_training_result`."""

    import mlflow

    if tracking_uri:
        mlflow.set_tracking_uri(tracking_uri)
    local_path = mlflow.artifacts.download_artifacts(artifact_uri=model_uri)
    with open(local_path, "rb") as handle:
        return cast(MatchPipeline, pickle.load(handle))


__all__ = ["DEFAULT_EXPERIMENT", "LoggedModel", "load_pipeline", "log_training_result"]
