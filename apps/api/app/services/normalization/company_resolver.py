"""Company resolution.

Forward-only, non-destructive company deduplication. The one-time
``match_key``/``domain`` backfill lives self-contained in migration
``0007_company_match_keys`` so it replays independent of this module.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import canonical
from opencareerbazaar_deduplication import company_domain
from opencareerbazaar_shared.fuzzy import DEFAULT_MIN_LENGTH, similarity_score
from opencareerbazaar_shared.text import normalize_company_name, normalize_for_match


def _escape_like(value: str) -> str:
    """Escape ``LIKE`` metacharacters so a slug's ``_``/``%`` aren't wildcards."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _as_utc(dt: datetime) -> datetime:
    """Coerce a naive datetime to UTC so survivor sorting is backend-agnostic.

    SQLite (tests) returns naive datetimes; Postgres returns aware ones.
    """
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class CompanyResolver:
    """Resolve a listing's company to an existing or new row.

    Forward-only and non-destructive: tiers reuse an existing company or
    create a new one; they never merge two existing rows. Query/flush-only
    — the caller owns the transaction.
    """

    def __init__(self, session: Session, *, fuzzy_threshold: int | None = None) -> None:
        self._s = session
        self._fuzzy_threshold = (
            fuzzy_threshold if fuzzy_threshold is not None else settings.fuzzy_company_threshold
        )

    def resolve(
        self,
        *,
        name: str,
        website_url: str | None = None,
        hq_country: str | None = None,
    ) -> canonical.Company:
        match_key = normalize_company_name(name)
        domain = company_domain(website_url)
        match = (
            self._by_domain(domain)
            or self._by_match_key(match_key)
            or self._by_fuzzy(match_key, hq_country)
        )
        if match is not None:
            return match
        return self._create(name=name, match_key=match_key, domain=domain)

    def by_ats_board(self, system: str, slug: str) -> canonical.Company | None:
        """Return the company registered for one ATS board."""
        rows = (
            self._s.execute(
                select(canonical.Company).where(
                    canonical.Company.ats_portal == system,
                    canonical.Company.ats_slug == slug,
                )
            )
            .scalars()
            .all()
        )
        return self._pick_survivor(rows)

    def _by_domain(self, domain: str | None) -> canonical.Company | None:
        # ``domain`` is already ``company_domain``-filtered by ``resolve`` (and
        # the stored ``domain`` column is too), so a denylisted host is never
        # an input here nor a row to match — no re-check needed.
        if domain is None:
            return None
        rows = (
            self._s.execute(select(canonical.Company).where(canonical.Company.domain == domain))
            .scalars()
            .all()
        )
        return self._pick_survivor(rows)

    def _by_match_key(self, match_key: str) -> canonical.Company | None:
        if not match_key:
            return None  # an empty key would collide every blank-named company
        rows = (
            self._s.execute(
                select(canonical.Company).where(canonical.Company.match_key == match_key)
            )
            .scalars()
            .all()
        )
        return self._pick_survivor(rows)

    def _by_fuzzy(self, match_key: str, hq_country: str | None) -> canonical.Company | None:
        if len(match_key) < DEFAULT_MIN_LENGTH:
            return None
        # The first token is an exact, index-usable prefix anchor: a typo in the
        # leading token is deliberately out of scope (it would force a full
        # table scan). LIKE metacharacters are escaped so a slug's own '_'/'%'
        # aren't treated as wildcards.
        first_token = match_key.split(" ", 1)[0]
        stmt = select(canonical.Company).where(
            canonical.Company.match_key.is_not(None),
            canonical.Company.match_key.like(f"{_escape_like(first_token)}%", escape="\\"),
        )
        if hq_country is not None:
            stmt = stmt.where(
                (canonical.Company.hq_country_iso2 == hq_country)
                | (canonical.Company.hq_country_iso2.is_(None))
            )
        candidates = self._s.execute(stmt).scalars().all()
        matched = [
            c
            for c in candidates
            if c.match_key and similarity_score(match_key, c.match_key) >= self._fuzzy_threshold
        ]
        if len({c.id for c in matched}) != 1:
            return None  # no match, or ambiguous -> never auto-merge
        return matched[0]

    def _pick_survivor(self, rows: Sequence[canonical.Company]) -> canonical.Company | None:
        if not rows:
            return None
        if len(rows) == 1:
            return rows[0]
        counts = self._s.execute(
            select(canonical.Job.company_id, func.count(canonical.Job.id))
            .where(canonical.Job.company_id.in_([r.id for r in rows]))
            .group_by(canonical.Job.company_id)
        ).all()
        job_counts: dict[uuid.UUID, int] = {row[0]: row[1] for row in counts}
        return sorted(
            rows,
            key=lambda c: (-job_counts.get(c.id, 0), _as_utc(c.created_at), str(c.id)),
        )[0]

    def _create(self, *, name: str, match_key: str, domain: str | None) -> canonical.Company:
        name_canonical = normalize_for_match(name)
        try:
            with self._s.begin_nested():
                company = canonical.Company(
                    name_canonical=name_canonical,
                    display_name=name,
                    match_key=match_key,
                    domain=domain,
                )
                self._s.add(company)
                self._s.flush()
            return company
        except IntegrityError:
            # Concurrent insert won the unique(name_canonical) guard.
            return self._s.execute(
                select(canonical.Company).where(canonical.Company.name_canonical == name_canonical)
            ).scalar_one()
