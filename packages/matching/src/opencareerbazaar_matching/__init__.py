"""Pure matching logic for opencareerbazaar.

This package holds the ORM-free, app-free core of the matching feature:
the scoring contracts, the deterministic overall-score computation, and the
profile redaction applied before any prompt leaves for an LLM provider.
Clients (completion, registry) are injected by the app layer; this package
never touches SQLAlchemy or ``apps/api`` directly.
"""

from __future__ import annotations

from .contracts import (
    DIMENSIONS,
    RATIONALE_MAX_LENGTH,
    JobDoc,
    LanguageProficiency,
    LlmMatchAssessment,
    MatchSubscores,
    MatchWeights,
    ProfileDoc,
)
from .features import (
    EXTRACTOR_NAME,
    FIT_FEATURE_NAMES,
    FeatureExtractor,
    TfidfStructuredExtractor,
    compute_fit_features,
    fit_feature_vector,
)
from .inference import MatchPipeline, MatchPrediction, MatchPredictor
from .llm_scorer import (
    DEFAULT_DIMENSIONS_SPEC,
    PROMPT_KEY,
    LlmMatchScore,
    LlmMatchScorer,
    MatchScoringParseError,
)
from .redaction import redact_profile
from .registry import LoggedModel, load_pipeline, log_training_result
from .scoring import NoScorableDimensionsError, compute_overall
from .training import (
    InsufficientTrainingDataError,
    RidgeMatchTrainer,
    TrainingExample,
    TrainingResult,
    evaluate_mae,
)

__all__ = [
    "DEFAULT_DIMENSIONS_SPEC",
    "DIMENSIONS",
    "EXTRACTOR_NAME",
    "FIT_FEATURE_NAMES",
    "PROMPT_KEY",
    "RATIONALE_MAX_LENGTH",
    "FeatureExtractor",
    "InsufficientTrainingDataError",
    "JobDoc",
    "LanguageProficiency",
    "LlmMatchAssessment",
    "LlmMatchScore",
    "LlmMatchScorer",
    "LoggedModel",
    "MatchPipeline",
    "MatchPrediction",
    "MatchPredictor",
    "MatchScoringParseError",
    "MatchSubscores",
    "MatchWeights",
    "NoScorableDimensionsError",
    "ProfileDoc",
    "RidgeMatchTrainer",
    "TfidfStructuredExtractor",
    "TrainingExample",
    "TrainingResult",
    "compute_fit_features",
    "compute_overall",
    "evaluate_mae",
    "fit_feature_vector",
    "load_pipeline",
    "log_training_result",
    "redact_profile",
]
