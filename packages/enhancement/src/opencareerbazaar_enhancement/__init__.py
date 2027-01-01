"""Post-deduplication LLM enhancement of merged job clusters.

Public surface: the global config model + loader and the single-call
enhancement pipeline. SQLAlchemy-free; the cluster-keyed outbox and the
Celery task live in ``apps/api`` because they need DB session access.

Depends on ``opencareerbazaar_normalization`` for the deterministic machinery
it reuses (jsonpath extractor, field coercers, extraction-error contract):
enhancement is strictly downstream of normalization, so the dependency is
one-way by design.
"""

from __future__ import annotations

from .config import EnhancementConfig, load_enhancement_config
from .pipeline import RANGE_FIELDS, EnhancementPipeline, EnhancementResult

__all__ = [
    "RANGE_FIELDS",
    "EnhancementConfig",
    "EnhancementPipeline",
    "EnhancementResult",
    "load_enhancement_config",
]
