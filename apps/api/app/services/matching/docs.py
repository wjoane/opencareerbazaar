"""Builders projecting ORM rows into the ORM-free ML training/inference docs.

``packages/matching`` never imports SQLAlchemy, so the app side owns the
mapping from persisted rows to :class:`~opencareerbazaar_matching.JobDoc` /
:class:`~opencareerbazaar_matching.ProfileDoc` (spec M29-T3/T4).

``ProfileDoc`` is assembled from two sources with different trust levels:

- **Evidence fields** come from the latest ``ProfileVersion`` data (resume
  extraction / manual edits): ``skills`` (top-level plus per-experience),
  ``years_experience`` (merged work-experience date spans, so overlapping
  roles are not double-counted), and ``education_level`` (keyword mapping of
  free-text degree names onto the shared ``EducationLevel`` scale).
- **Preference fields** come from the profile's stored match filter, which is
  already validated and enum-typed: ``languages`` (ISO code + CEFR level),
  ``country_iso2``, ``open_to_remote``, and ``desired_salary_min``. The filter
  states what the user wants to be matched against, which is exactly the fixed
  side a per-profile model conditions on.

Anything either source does not state stays ``None``/empty — the fit-features
treat unknowns as neutral, never as zero.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

from app.core.config import settings
from app.models.cluster import JobCluster
from app.schemas.clusters import ClusterFilters
from opencareerbazaar_documents import ProfileData
from opencareerbazaar_matching import JobDoc, LanguageProficiency, ProfileDoc
from opencareerbazaar_shared.enums import EDUCATION_ORDER, EducationLevel, RemotePolicy

_MONTHS_PER_YEAR = 12

_DATE_PATTERN = re.compile(r"^(?P<year>\d{4})(?:-(?P<month>\d{2}))?$")

_EDUCATION_KEYWORDS: tuple[tuple[EducationLevel, re.Pattern[str]], ...] = (
    (EducationLevel.PHD, re.compile(r"\bph\.?\s?d\b|\bdoctor|\bdphil\b")),
    (
        EducationLevel.MASTER,
        re.compile(r"\bmaster|\bm\.?\s?sc\b|\bmba\b|\bm\.?\s?a\b|\bm\.?\s?eng\b"),
    ),
    (
        EducationLevel.BACHELOR,
        re.compile(r"\bbachelor|\bb\.?\s?sc\b|\bb\.?\s?a\b|\bb\.?\s?eng\b|\blicence\b"),
    ),
    (EducationLevel.ASSOCIATE, re.compile(r"\bassociate")),
    (
        EducationLevel.HIGH_SCHOOL,
        re.compile(r"\bhigh\s?school\b|\babitur\b|\bsecondary\b|\bged\b"),
    ),
)


def build_job_doc(cluster: JobCluster) -> JobDoc:
    """Project a ``JobCluster`` row (plus language/location rows) into a ``JobDoc``.

    The description is truncated to ``matching_job_description_max_chars`` —
    the same cap the LLM scoring path applies — so both scoring paths see the
    same job text.
    """
    description = cluster.description_plain or ""
    return JobDoc(
        cluster_id=str(cluster.id),
        title=cluster.title or "",
        description=description[: settings.matching_job_description_max_chars],
        employment_type=cluster.employment_type,
        contract_term=cluster.contract_term,
        seniority=cluster.seniority,
        remote_policy=cluster.remote_policy,
        salary_min=None if cluster.salary_min is None else float(cluster.salary_min),
        salary_max=None if cluster.salary_max is None else float(cluster.salary_max),
        salary_currency=cluster.salary_currency,
        salary_period=cluster.salary_period,
        experience_min_years=(
            None
            if cluster.experience_min_years is None
            else float(cluster.experience_min_years)
        ),
        experience_max_years=(
            None
            if cluster.experience_max_years is None
            else float(cluster.experience_max_years)
        ),
        education_min=cluster.education_min,
        skills=list(cluster.skills or []),
        languages=[
            LanguageProficiency(
                language_iso639_1=lang.language_iso639_1, level=lang.level
            )
            for lang in cluster.languages
        ],
        country_iso2=[
            loc.country_iso2 for loc in cluster.locations if loc.country_iso2
        ],
    )


def build_profile_doc(
    data: ProfileData, filters: ClusterFilters, *, as_of: datetime | None = None
) -> ProfileDoc:
    """Assemble the fixed candidate side of a per-profile model.

    *as_of* anchors the duration of still-running work experiences (defaults
    to now); injectable so the derived ``years_experience`` is testable.
    """
    open_to_remote = filters.remote_policy is None or any(
        policy in (RemotePolicy.REMOTE, RemotePolicy.HYBRID)
        for policy in filters.remote_policy
    )
    return ProfileDoc(
        skills=_collect_skills(data),
        years_experience=_derive_years_experience(data, as_of=as_of),
        education_level=_derive_education_level(data),
        languages=[
            LanguageProficiency(
                language_iso639_1=lang.language_iso639_1, level=lang.level
            )
            for lang in (filters.languages or [])
        ],
        country_iso2=list(filters.country_iso2 or []),
        open_to_remote=open_to_remote,
        desired_salary_min=(
            None if filters.salary_min is None else float(filters.salary_min)
        ),
    )


def _collect_skills(data: ProfileData) -> list[str]:
    seen: set[str] = set()
    collected: list[str] = []
    for skill in [*data.skills, *(s for exp in data.work_experience for s in exp.skills)]:
        normalized = skill.strip().lower()
        if normalized and normalized not in seen:
            seen.add(normalized)
            collected.append(skill.strip())
    return collected


def _month_index(raw: str | None) -> int | None:
    """``"YYYY"`` / ``"YYYY-MM"`` → months since year 0; ``None`` if unparseable.

    A year-only date resolves to January — coarse, but symmetric on both ends
    of a range, so multi-year spans stay accurate to within a year.
    """
    if raw is None:
        return None
    match = _DATE_PATTERN.match(raw.strip())
    if match is None:
        return None
    month = int(match.group("month") or 1)
    if not 1 <= month <= _MONTHS_PER_YEAR:
        return None
    return int(match.group("year")) * _MONTHS_PER_YEAR + (month - 1)


def _derive_years_experience(
    data: ProfileData, *, as_of: datetime | None = None
) -> float | None:
    """Total years covered by the work-experience date ranges.

    Intervals are merged before summing so concurrent roles are counted once.
    Entries without a parseable start date are skipped; a missing end date
    means the role is ongoing and runs to *as_of*. ``None`` when no entry has
    a parseable start.
    """
    now = as_of or datetime.now(tz=timezone.utc)
    now_index = now.year * _MONTHS_PER_YEAR + (now.month - 1)

    intervals: list[tuple[int, int]] = []
    for experience in data.work_experience:
        start = _month_index(experience.start_date)
        if start is None:
            continue
        end = _month_index(experience.end_date)
        if end is None:
            end = now_index if experience.end_date is None else start
        intervals.append((start, max(start, end)))
    if not intervals:
        return None

    intervals.sort()
    total_months = 0
    merged_start, merged_end = intervals[0]
    for start, end in intervals[1:]:
        if start <= merged_end:
            merged_end = max(merged_end, end)
        else:
            total_months += merged_end - merged_start
            merged_start, merged_end = start, end
    total_months += merged_end - merged_start
    return total_months / _MONTHS_PER_YEAR


def _derive_education_level(data: ProfileData) -> EducationLevel | None:
    """Highest ``EducationLevel`` recognizable in the free-text degree names."""
    best: EducationLevel | None = None
    for entry in data.education:
        degree = (entry.degree or "").lower()
        if not degree:
            continue
        for level, pattern in _EDUCATION_KEYWORDS:
            if pattern.search(degree):
                if best is None or EDUCATION_ORDER.index(level) > EDUCATION_ORDER.index(
                    best
                ):
                    best = level
                break
    return best


__all__ = ["build_job_doc", "build_profile_doc"]
