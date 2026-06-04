from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from app.services.deduplication.matchers import FuzzyTitleTier


@dataclass
class _Loc:
    is_primary: bool = True
    country_iso2: str | None = "US"


@dataclass
class _Version:
    title: str
    job_id: uuid.UUID
    locations: list = field(default_factory=lambda: [_Loc()])


@dataclass
class _Job:
    id: uuid.UUID
    company_id: uuid.UUID


class _FakeSession:
    """Returns the self Job on .get(); .execute() yields (job, version) rows."""

    def __init__(self, self_job: _Job, rows: list[tuple[_Job, _Version]]):
        self._self_job = self_job
        self._rows = rows

    def get(self, _model, _pk):
        return self._self_job

    def execute(self, _stmt):
        rows = self._rows

        class _Result:
            def all(self_inner):
                return rows

        return _Result()


def _make(title: str, candidate_titles: list[str]):
    company = uuid.uuid4()
    self_job = _Job(id=uuid.uuid4(), company_id=company)
    version = _Version(title=title, job_id=self_job.id)
    rows = []
    for t in candidate_titles:
        cj = _Job(id=uuid.uuid4(), company_id=company)
        cv = _Version(title=t, job_id=cj.id)
        rows.append((cj, cv))
    return version, _FakeSession(self_job, rows)


def test_above_threshold_matches() -> None:
    version, session = _make("Senior Software Engineer", ["Senior Software Enginer"])
    tier = FuzzyTitleTier(threshold=90, min_length=5)
    assert len(tier.find_candidates(version=version, session=session)) == 1


def test_below_threshold_no_match() -> None:
    version, session = _make("Senior Software Engineer", ["Junior Product Designer"])
    tier = FuzzyTitleTier(threshold=90, min_length=5)
    assert tier.find_candidates(version=version, session=session) == []


def test_short_self_title_skips_tier() -> None:
    version, session = _make("QA", ["QA"])  # normalized len 2 < min_length
    tier = FuzzyTitleTier(threshold=90, min_length=5)
    assert tier.find_candidates(version=version, session=session) == []


def test_short_candidate_title_skipped() -> None:
    version, session = _make("Quality Engineer", ["QA"])
    tier = FuzzyTitleTier(threshold=90, min_length=5)
    assert tier.find_candidates(version=version, session=session) == []
