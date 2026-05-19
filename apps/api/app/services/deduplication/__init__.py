"""Deduplication service: tiered matcher + cluster persistence.

The pure-Python primitives (Pydantic contracts, MergeStrategy, fuzzy
title helper) live in ``packages/deduplication``; this module owns the
SQLAlchemy-bound parts.
"""

from __future__ import annotations
