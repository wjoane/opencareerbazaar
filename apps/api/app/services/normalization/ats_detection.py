"""ATS detection: post-scrape, pre-normalization skip decision.

Decides whether a scraped aggregator listing should be skipped because its
employer is ingested via a templated ATS board. Flush-only — the caller owns
the transaction.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from bs4 import BeautifulSoup
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import canonical
from app.services.normalization.company_resolver import CompanyResolver
from opencareerbazaar_deduplication import AtsHit, match_ats
from opencareerbazaar_normalization import (
    DetectionFields,
    extract_detection_fields,
    FieldMappingConfig,
)
from opencareerbazaar_shared.text import normalize_company_name


@dataclass(frozen=True)
class AtsDetectionResult:
    skipped: bool
    reason: str | None = None
    company_id: uuid.UUID | None = None
    ats_system: str | None = None
    ats_slug: str | None = None


_CONTINUE = AtsDetectionResult(skipped=False)


class AtsDetectionService:
    """Stateless; query/flush-only. The caller commits or rolls back."""

    def __init__(self, session: Session) -> None:
        self._s = session

    def detect(
        self,
        *,
        is_ats_portal: bool,
        active_ats_systems: set[str],
        envelope: dict[str, Any],
        config: FieldMappingConfig,
        canonical_url: str,
    ) -> AtsDetectionResult:
        if is_ats_portal:
            return _CONTINUE  # ATS boards are authoritative; never self-skip

        fields = extract_detection_fields(envelope=envelope, config=config)
        hit = self._find_ats(fields, canonical_url, active_ats_systems)
        if hit is not None:
            return self._detect_from_link(hit, fields.company_name)

        on_ats = self._lookup_on_ats(fields.company_name, active_ats_systems)
        if on_ats is None:
            return _CONTINUE  # continue path creates no company (persist does)
        return AtsDetectionResult(
            skipped=True,
            reason="company already on ATS",
            company_id=on_ats.id,
            ats_system=on_ats.ats_portal,
            ats_slug=on_ats.ats_slug,
        )

    def _detect_from_link(self, hit: AtsHit, company_name: str | None) -> AtsDetectionResult:
        """Register the linked board, and skip only if that board supplies the job.

        A company holds one board and is never re-bound. When it already holds a
        different one, the linked board is not scraped, so skipping would lose
        the job. The same holds for a board that has returned no jobs: it may be
        closed or empty. Copies kept this way are merged by deduplication.
        """
        company = CompanyResolver(self._s).resolve(name=company_name or hit.slug)
        if company.ats_portal is None:
            company.ats_portal = hit.system_id
            company.ats_slug = hit.slug
            self._s.flush()
        if (company.ats_portal, company.ats_slug) != (hit.system_id, hit.slug):
            return _CONTINUE
        if company.ats_verified_at is None:
            return _CONTINUE
        return AtsDetectionResult(
            skipped=True,
            reason="ATS link detected",
            company_id=company.id,
            ats_system=hit.system_id,
            ats_slug=hit.slug,
        )

    def _lookup_on_ats(self, name: str | None, active: set[str]) -> canonical.Company | None:
        """Existing company with a verified board on an *active* ATS, by match_key.

        Forward-only dedup never merges rows, so several companies can share a
        ``match_key`` — and that key can span *genuinely distinct employers*,
        not just one employer split into rows. Skipping on the name alone would
        then drop a real job whenever an unrelated same-named employer happened
        to be on an ATS. So we only skip when the name is unambiguous: distinct
        non-null ``domain`` values among the same-key rows are the signal that
        the name resolves to more than one employer, and we refuse to skip
        there. A false continue is cheap (downstream dedup reconciles the
        possibly-redundant version); a false skip is not (the job is lost).

        Ordering by id breaks ties deterministically regardless of insertion
        order. An empty ``active`` set matches nothing, so short-circuit.
        """
        if not name or not active:
            return None
        match_key = normalize_company_name(name)
        if not match_key:
            return None
        rows = (
            self._s.execute(
                select(canonical.Company)
                .where(canonical.Company.match_key == match_key)
                .order_by(canonical.Company.id)
            )
            .scalars()
            .all()
        )
        bound = [c for c in rows if c.ats_portal in active and c.ats_verified_at is not None]
        if not bound:
            return None
        if len({c.domain for c in rows if c.domain is not None}) > 1:
            return None  # name maps to multiple employer domains -> ambiguous
        return bound[0]

    def _find_ats(
        self, fields: DetectionFields, canonical_url: str, active: set[str]
    ) -> AtsHit | None:
        for url in (fields.apply_url, canonical_url):
            hit = match_ats(url)
            if hit is not None and hit.system_id in active:
                return hit
        if fields.description_html:
            return self._scan_html(fields.description_html, active)
        return None

    @staticmethod
    def _scan_html(html: str, active: set[str]) -> AtsHit | None:
        """Scan a listing's description for an outbound ATS apply link.

        Requires ``description_html`` to be extracted as raw HTML: a portal
        whose config maps the field through ``html_to_text`` strips the
        ``<a href>`` anchors and silently disables this fallback tier.
        """
        soup = BeautifulSoup(html, "html.parser")
        for anchor in soup.find_all("a", href=True):
            hit = match_ats(anchor["href"])
            if hit is not None and hit.system_id in active:
                return hit
        return None
