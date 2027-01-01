# packages/deduplication/tests/test_enums.py
"""Enum catalog mirrors spec §6."""

from __future__ import annotations

from opencareerbazaar_deduplication.enums import DedupJobStatus, MatchReason


def test_match_reason_values() -> None:
    assert {m.value for m in MatchReason} == {
        "url",
        "fingerprint_strict",
        "fingerprint_loose",
        "fuzzy_title",
        "singleton",
    }


def test_match_reason_is_str() -> None:
    # StrEnum members compare equal to their string value so SQLAlchemy
    # bound parameters and Pydantic validators don't need conversions.
    assert MatchReason.URL == "url"
    assert MatchReason("fuzzy_title") is MatchReason.FUZZY_TITLE


def test_dedup_job_status_values() -> None:
    assert {s.value for s in DedupJobStatus} == {
        "pending",
        "in_progress",
        "done",
        "failed",
    }


def test_dedup_job_status_is_str() -> None:
    assert DedupJobStatus.PENDING == "pending"
