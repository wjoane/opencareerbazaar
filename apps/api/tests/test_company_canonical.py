"""The company dedup key folds accents (Nestlé == Nestle)."""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import canonical
from jobfitengine_shared.text import normalize_for_match


def test_normalizer_contract_used_by_service() -> None:
    # _upsert_company computes name_canonical via this helper; pin the
    # contract so the accent-insensitive key cannot silently regress.
    assert normalize_for_match("Nestlé") == normalize_for_match("Nestle") == "nestle"


def test_accented_and_plain_company_share_one_row(db: Session) -> None:
    # Two inserts using the canonical key the service computes.
    for raw_name in ("Nestlé", "NESTLE", "  nestle  "):
        key = normalize_for_match(raw_name)
        existing = db.execute(
            select(canonical.Company).where(canonical.Company.name_canonical == key)
        ).scalar_one_or_none()
        if existing is None:
            db.add(canonical.Company(name_canonical=key, display_name=raw_name))
            db.flush()
    count = db.execute(
        select(func.count()).select_from(canonical.Company)
    ).scalar_one()
    assert count == 1
