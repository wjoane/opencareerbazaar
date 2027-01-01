"""Matcher tiers + TieredMatcher orchestrator.

A tier reads a current ``JobVersion`` and returns candidate ``Job``
rows that match it under that tier's signal. ``TieredMatcher`` walks
the tiers in priority order and stops on the first non-empty result.

Lives in apps/api because every concrete tier queries SQLAlchemy
state. The pure fuzzy-title helper used by tier 4 lives in
``packages/deduplication/fuzzy_title.py``.
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime, timezone
from typing import Iterable, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import canonical, cluster as cluster_models
from opencareerbazaar_deduplication import MatchReason, normalize_title
from opencareerbazaar_shared.fuzzy import (
    DEFAULT_MIN_LENGTH,
    DEFAULT_SIMILARITY_THRESHOLD,
    similarity_score,
)
from opencareerbazaar_shared.logging import Logger, get_logger
from opencareerbazaar_normalization import NormalizationStatus


class MatcherTier(Protocol):
    """One tier of the deterministic matcher.

    ``find_candidates`` returns Jobs whose current version matches the
    given version under this tier's signal. The orchestrator filters
    candidates to those already assigned to a cluster (the "join" path)
    and falls through to the next tier when nothing comes back.
    """

    @property
    def name(self) -> MatchReason: ...

    def find_candidates(
        self,
        *,
        version: canonical.JobVersion,
        session: Session,
    ) -> list[canonical.Job]: ...


class UrlMatcherTier:
    """Tier 1: jobs sharing the same ``canonical_url``."""

    name: MatchReason = MatchReason.URL

    def find_candidates(
        self,
        *,
        version: canonical.JobVersion,
        session: Session,
    ) -> list[canonical.Job]:
        self_job = session.get(canonical.Job, version.job_id)
        if self_job is None or not self_job.canonical_url:
            return []
        rows = (
            session.execute(
                select(canonical.Job).where(
                    canonical.Job.canonical_url == self_job.canonical_url,
                    canonical.Job.id != self_job.id,
                )
            )
            .scalars()
            .all()
        )
        return list(rows)


class StrictFingerprintTier:
    """Tier 2: jobs whose current version shares ``fingerprint_hash``."""

    name: MatchReason = MatchReason.FINGERPRINT_STRICT

    def find_candidates(
        self,
        *,
        version: canonical.JobVersion,
        session: Session,
    ) -> list[canonical.Job]:
        if not version.fingerprint_hash:
            return []
        stmt = (
            select(canonical.Job)
            .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
            .where(
                canonical.JobVersion.fingerprint_hash == version.fingerprint_hash,
                canonical.JobVersion.is_current.is_(True),
                canonical.JobVersion.normalization_status == NormalizationStatus.COMPLETED,
                canonical.Job.id != version.job_id,
            )
        )
        return list(session.execute(stmt).scalars().all())


class LooseFingerprintTier:
    """Tier 3: jobs whose current version shares ``fingerprint_loose``."""

    name: MatchReason = MatchReason.FINGERPRINT_LOOSE

    def find_candidates(
        self,
        *,
        version: canonical.JobVersion,
        session: Session,
    ) -> list[canonical.Job]:
        if not version.fingerprint_loose:
            return []
        stmt = (
            select(canonical.Job)
            .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
            .where(
                canonical.JobVersion.fingerprint_loose == version.fingerprint_loose,
                canonical.JobVersion.is_current.is_(True),
                canonical.JobVersion.normalization_status == NormalizationStatus.COMPLETED,
                canonical.Job.id != version.job_id,
            )
        )
        return list(session.execute(stmt).scalars().all())


def _primary_country_for(version: canonical.JobVersion) -> str | None:
    """Return the country_iso2 of the primary location on this version."""

    for loc in version.locations:
        if loc.is_primary and loc.country_iso2:
            return loc.country_iso2
    return None


class FuzzyTitleTier:
    """Tier 4: rapidfuzz title match inside a (company_id, country) block.

    Titles whose normalized form is shorter than ``min_length`` are not
    fuzzy-compared — the tier yields no candidates for them.
    """

    name: MatchReason = MatchReason.FUZZY_TITLE

    def __init__(
        self,
        *,
        threshold: int = DEFAULT_SIMILARITY_THRESHOLD,
        min_length: int = DEFAULT_MIN_LENGTH,
    ) -> None:
        self._threshold = threshold
        self._min_length = min_length

    def find_candidates(
        self,
        *,
        version: canonical.JobVersion,
        session: Session,
    ) -> list[canonical.Job]:
        self_job = session.get(canonical.Job, version.job_id)
        if self_job is None:
            return []
        country = _primary_country_for(version)
        if country is None:
            return []
        self_title = normalize_title(version.title)
        if len(self_title) < self._min_length:
            return []

        stmt = (
            select(canonical.Job, canonical.JobVersion)
            .join(canonical.JobVersion, canonical.JobVersion.job_id == canonical.Job.id)
            .join(
                canonical.JobLocation,
                canonical.JobLocation.job_version_id == canonical.JobVersion.id,
            )
            .where(
                canonical.Job.company_id == self_job.company_id,
                canonical.Job.id != self_job.id,
                canonical.JobVersion.is_current.is_(True),
                canonical.JobVersion.normalization_status == NormalizationStatus.COMPLETED,
                canonical.JobLocation.is_primary.is_(True),
                canonical.JobLocation.country_iso2 == country,
            )
        )
        results: list[canonical.Job] = []
        seen: set[uuid.UUID] = set()
        for job, candidate_version in session.execute(stmt).all():
            if job.id in seen:
                continue
            cand_title = normalize_title(candidate_version.title)
            if len(cand_title) < self._min_length:
                continue
            if similarity_score(self_title, cand_title) >= self._threshold:
                seen.add(job.id)
                results.append(job)
        return results


class TieredMatcher:
    """Walks tiers in priority order; short-circuits on first non-empty result."""

    _loggers: dict[str, Logger] = {}

    def __init__(self, tiers: Iterable[MatcherTier]) -> None:
        self._tiers: tuple[MatcherTier, ...] = tuple(tiers)

    def _logger_for(self, portal_id: str) -> Logger:
        if portal_id not in self._loggers:
            self._loggers[portal_id] = get_logger("deduplication", portal_id)
        return self._loggers[portal_id]

    @classmethod
    def default(
        cls,
        *,
        title_threshold: int = DEFAULT_SIMILARITY_THRESHOLD,
        min_length: int = DEFAULT_MIN_LENGTH,
    ) -> "TieredMatcher":
        return cls(
            (
                UrlMatcherTier(),
                StrictFingerprintTier(),
                LooseFingerprintTier(),
                FuzzyTitleTier(threshold=title_threshold, min_length=min_length),
            )
        )

    def find_or_create(
        self,
        *,
        version: canonical.JobVersion,
        session: Session,
        portal_id: str = "general",
    ) -> tuple[cluster_models.JobCluster, MatchReason]:
        for tier in self._tiers:
            candidates = tier.find_candidates(version=version, session=session)
            if not candidates:
                self._logger_for(portal_id).debug(
                    "tier produced no candidates", version_id=str(version.id), tier=tier.name.value
                )
                continue

            # Lock self + candidates in deterministic order so concurrent
            # workers processing duplicates of each other serialize here
            # rather than each creating its own singleton cluster.
            lock_ids = sorted({version.job_id} | {c.id for c in candidates})
            locked = {
                j.id: j
                for j in session.execute(
                    select(canonical.Job)
                    .where(canonical.Job.id.in_(lock_ids))
                    .order_by(canonical.Job.id)
                    .with_for_update()
                ).scalars()
            }

            # Re-run the tier predicate now that we hold locks; restrict to
            # jobs we locked so we don't act on candidates that appeared or
            # changed between the first discovery and lock acquisition.
            locked_ids = set(locked)
            revalidated = [
                c
                for c in tier.find_candidates(version=version, session=session)
                if c.id in locked_ids
            ]
            if not revalidated:
                self._logger_for(portal_id).debug(
                    "tier candidates voided after lock",
                    version_id=str(version.id),
                    tier=tier.name.value,
                    candidates_before=len(candidates),
                    candidates_after=0,
                )
                continue

            clustered = [locked[c.id] for c in revalidated if locked[c.id].cluster_id is not None]
            if not clustered:
                continue
            picked = self._pick_cluster(clustered, session=session)
            self._logger_for(portal_id).debug(
                "cluster matched via tier",
                version_id=str(version.id),
                tier=tier.name.value,
                cluster_id=str(picked.id),
                candidate_count=len(revalidated),
            )
            return picked, tier.name
        singleton = self._create_singleton(version=version, session=session)
        self._logger_for(portal_id).debug(
            "no tier matched, singleton created",
            version_id=str(version.id),
            cluster_id=str(singleton.id),
        )
        return singleton, MatchReason.SINGLETON

    @staticmethod
    def _pick_cluster(
        candidates: list[canonical.Job],
        *,
        session: Session,
    ) -> cluster_models.JobCluster:
        """Cluster with the most matched members wins; ties → lowest UUID."""

        counts: Counter[uuid.UUID] = Counter(
            c.cluster_id for c in candidates if c.cluster_id is not None
        )
        ((winner_id, _),) = sorted(
            counts.items(),
            key=lambda kv: (-kv[1], str(kv[0])),
        )[:1]
        cluster_obj = session.get(cluster_models.JobCluster, winner_id)
        assert cluster_obj is not None, "cluster_id on Job pointed to a missing JobCluster"
        return cluster_obj

    @staticmethod
    def _create_singleton(
        *,
        version: canonical.JobVersion,
        session: Session,
    ) -> cluster_models.JobCluster:
        now = datetime.now(tz=timezone.utc)
        cluster_obj = cluster_models.JobCluster(
            match_reason=MatchReason.SINGLETON,
            merge_strategy="pending",  # filled in by the merge step
            fingerprint_strict=version.fingerprint_hash,
            fingerprint_loose=version.fingerprint_loose,
            member_count=1,
            merged_at=now,
            created_at=now,
            updated_at=now,
            title=version.title,
            description_markdown=version.description_markdown,
        )
        session.add(cluster_obj)
        session.flush()
        return cluster_obj
