"""Bounded process-level LRU cache of loaded match predictors (M29-T5).

Loading a predictor means downloading the pickled pipeline artifact from
MLflow/MinIO — far too slow to repeat per scored cluster. The scoring worker
therefore keeps loaded :class:`~opencareerbazaar_matching.MatchPredictor` objects
in one :class:`PredictorCache` per process, keyed by ``match_models.id``: a
retrain activates a *new* model row, so a cache entry can never serve a stale
artifact for its key.

The worker image is shared across every Celery queue, so the cache is small
and strictly bounded (``MATCHING_MODEL_CACHE_SIZE``); the least recently used
predictor is evicted on overflow. The artifact download runs outside the lock
so a slow MLflow round-trip never blocks other threads; two threads racing on
the same cold key both load, and the loser's copy is dropped on insert.
"""

from __future__ import annotations

import threading
import uuid
from collections import OrderedDict
from typing import Callable

from app.core.config import settings
from opencareerbazaar_matching import MatchPipeline, MatchPredictor, load_pipeline

PipelineLoader = Callable[[str], MatchPipeline]


def _default_loader(model_uri: str) -> MatchPipeline:
    return load_pipeline(model_uri, tracking_uri=settings.mlflow_tracking_uri)


class PredictorCache:
    """An LRU map ``match_models.id -> MatchPredictor`` with a hard size bound."""

    def __init__(self, max_size: int, *, loader: PipelineLoader | None = None) -> None:
        if max_size < 1:
            raise ValueError(f"cache size must be positive, got {max_size}")
        self._max_size = max_size
        self._loader = loader or _default_loader
        self._lock = threading.Lock()
        self._entries: OrderedDict[uuid.UUID, MatchPredictor] = OrderedDict()

    def get(self, model_id: uuid.UUID, model_uri: str) -> MatchPredictor:
        """Return the cached predictor for *model_id*, loading it on a miss."""
        with self._lock:
            cached = self._entries.get(model_id)
            if cached is not None:
                self._entries.move_to_end(model_id)
                return cached

        predictor = MatchPredictor(self._loader(model_uri))

        with self._lock:
            existing = self._entries.get(model_id)
            if existing is not None:
                self._entries.move_to_end(model_id)
                return existing
            self._entries[model_id] = predictor
            while len(self._entries) > self._max_size:
                self._entries.popitem(last=False)
        return predictor

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, model_id: uuid.UUID) -> bool:
        return model_id in self._entries


__all__ = ["PipelineLoader", "PredictorCache"]
