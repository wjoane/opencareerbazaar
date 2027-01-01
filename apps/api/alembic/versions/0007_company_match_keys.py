"""add match_key and domain to companies + value-only backfill

Revision ID: 0007_company_match_keys
Revises: 0006_drop_input_ref_srv_default
Create Date: 2026-06-21 00:00:00.000000

The normalization used for the backfill is intentionally *snapshotted* inline
rather than imported from ``app.services.normalization`` — a migration must
replay deterministically against the schema as of this revision, independent of
how the live ``normalize_company_name`` / ``company_domain`` helpers (and the
ATS denylist they draw on) evolve later. Duplicating the logic here is the
standard migration exception to DRY. The stored ``domain`` mirrors the live
``company_domain``: a shared ATS/aggregator host identifies no single employer,
so it is dropped rather than persisted as if it did.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Sequence, Union
from urllib.parse import urlparse

import sqlalchemy as sa
from alembic import op

revision: str = "0007_company_match_keys"
down_revision: Union[str, None] = "0006_drop_input_ref_srv_default"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_BACKFILL_BATCH = 1000

_COMPANY_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_LEGAL_SUFFIXES = frozenset(
    {
        "inc",
        "incorporated",
        "llc",
        "llp",
        "ltd",
        "limited",
        "corp",
        "corporation",
        "co",
        "company",
        "gmbh",
        "ag",
        "sa",
        "nv",
        "bv",
        "oy",
        "ab",
        "as",
        "plc",
        "pty",
        "srl",
        "sarl",
        "sl",
        "kg",
        "ug",
        "kk",
        "pte",
        "spa",
    }
)

# Snapshot of ``company_identity.ATS_DOMAIN_DENYLIST`` as of this revision
# (registry-derived templatable hosts + non-templatable ATS hosts), frozen so
# the backfill replays identically even as the live denylist grows.
_ATS_DOMAIN_DENYLIST = frozenset(
    {
        "ashbyhq.com",
        "lever.co",
        "greenhouse.io",
        "workable.com",
        "recruitee.com",
        "bamboohr.com",
        "smartrecruiters.com",
        "breezy.hr",
        "workday.com",
        "myworkdayjobs.com",
        "teamtailor.com",
        "personio.com",
        "jobvite.com",
        "icims.com",
    }
)


def _strip_accents(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _normalize_company_name(value: str) -> str:
    text = _strip_accents(value.strip().lower()).replace(".", "")
    text = _COMPANY_PUNCT_RE.sub(" ", text)
    tokens = text.split()
    stripped = list(tokens)
    while stripped and stripped[-1] in _LEGAL_SUFFIXES:
        stripped.pop()
    return " ".join(stripped or tokens)


def _extract_domain(website_url: str | None) -> str | None:
    if not website_url or not website_url.strip():
        return None
    raw = website_url.strip()
    if "//" not in raw:
        raw = "//" + raw
    host = urlparse(raw).hostname
    if not host:
        return None
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    if "." not in host:
        return None
    return host


def _is_denylisted_domain(host: str | None) -> bool:
    if not host:
        return False
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in _ATS_DOMAIN_DENYLIST)


def _company_domain(website_url: str | None) -> str | None:
    """Employer domain to persist, or ``None`` for a shared ATS/aggregator host.

    Mirrors the live ``company_identity.company_domain`` so backfilled rows and
    rows the resolver writes later carry the same ``domain`` semantics.
    """
    domain = _extract_domain(website_url)
    if domain is None or _is_denylisted_domain(domain):
        return None
    return domain


def _backfill_company_identity(bind: sa.engine.Connection) -> None:
    """Populate ``companies.match_key`` / ``domain`` from existing rows.

    Value-only: no inserts, deletes, or ``company_id`` changes. Streamed and
    updated in batches so the backfill stays bounded in memory on large tables.
    """
    companies = sa.table(
        "companies",
        sa.column("id"),
        sa.column("display_name"),
        sa.column("website_url"),
        sa.column("match_key"),
        sa.column("domain"),
    )
    update_stmt = (
        companies.update()
        .where(companies.c.id == sa.bindparam("b_id"))
        .values(match_key=sa.bindparam("b_match_key"), domain=sa.bindparam("b_domain"))
    )
    result = bind.execute(
        sa.select(
            companies.c.id, companies.c.display_name, companies.c.website_url
        ).execution_options(stream_results=True)
    )
    batch: list[dict[str, object]] = []
    for row in result:
        batch.append(
            {
                "b_id": row.id,
                "b_match_key": _normalize_company_name(row.display_name),
                "b_domain": _company_domain(row.website_url),
            }
        )
        if len(batch) >= _BACKFILL_BATCH:
            bind.execute(update_stmt, batch)
            batch.clear()
    if batch:
        bind.execute(update_stmt, batch)


def upgrade() -> None:
    op.add_column("companies", sa.Column("match_key", sa.String(length=512), nullable=True))
    op.add_column("companies", sa.Column("domain", sa.String(length=255), nullable=True))
    # ``text_pattern_ops`` so the prefix ``LIKE`` in the fuzzy resolver tier is
    # index-served on any collation; it still serves match_key equality lookups.
    op.create_index(
        "ix_companies_match_key",
        "companies",
        ["match_key"],
        postgresql_ops={"match_key": "text_pattern_ops"},
    )
    op.create_index("ix_companies_domain", "companies", ["domain"])
    _backfill_company_identity(op.get_bind())


def downgrade() -> None:
    op.drop_index("ix_companies_domain", table_name="companies")
    op.drop_index("ix_companies_match_key", table_name="companies")
    op.drop_column("companies", "domain")
    op.drop_column("companies", "match_key")
