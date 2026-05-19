"""Cross-portal deduplication of normalized job versions.

Public surface: enums, Pydantic contracts, the MergeStrategy protocol,
the default RecencyFillStrategy, and the pure fuzzy-title helper.

SQLAlchemy-bound matchers and the DeduplicationService persistence
layer live in ``apps/api/app/services/deduplication/`` — they need DB
session access to find candidate jobs, which keeps this package
SQLAlchemy-free.
"""

from __future__ import annotations

__all__: list[str] = []
