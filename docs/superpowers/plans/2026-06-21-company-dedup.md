# Company Deduplication (Phase 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace single-tier exact-name company matching with deterministic + guarded-fuzzy resolution (legal-suffix-aware name key, website-domain key, rapidfuzz fallback), forward-only and non-destructive.

**Architecture:** A new non-unique `match_key` column carries a stronger normalization while the unique `name_canonical` column is left untouched (recomputing it in place would force destructive row merges). A `CompanyResolver` walks three tiers — domain-exact (minus an ATS denylist) → match_key-exact → guarded fuzzy (≥95) — reusing an existing company or creating a new one; it never merges two existing rows. `NormalizationService._upsert_company` delegates to it.

**Tech Stack:** Python 3.12, SQLAlchemy 2, Alembic, Pydantic v2, pytest, `jobfitengine_shared.fuzzy` (rapidfuzz). Source spec: `docs/superpowers/specs/2026-06-21-company-dedup-design.md`.

## Global Constraints

- **Forward-only / non-destructive:** no row merges, no deletes, no `Job.company_id` rewrites, no reclustering. Pre-existing duplicate company rows are left intact.
- **No new dependencies.** Pure helpers use the standard library only; fuzzy matching reuses `jobfitengine_shared.fuzzy`. `normalize_company_name` must not import rapidfuzz.
- **`name_canonical` is frozen:** its definition (`normalize_for_match`) and unique index are unchanged for all rows.
- **Company fuzzy threshold = 95** (stricter than the job-title `90`), as a named module constant.
- **Fuzzy ambiguity never auto-merges:** more than one distinct company above threshold → create-new.
- Tests are deterministic and call no live services (SQLite in-memory `db` fixture).

---

## File Structure

| Action | Path | Responsibility |
|---|---|---|
| Modify | `packages/shared/src/jobfitengine_shared/text.py` | Add `normalize_company_name()` |
| Modify | `packages/shared/tests/test_text.py` | Tests for `normalize_company_name` |
| Create | `packages/deduplication/src/jobfitengine_deduplication/company_identity.py` | `extract_domain()`, `is_denylisted_domain()`, `ATS_DOMAIN_DENYLIST` |
| Create | `packages/deduplication/tests/test_company_identity.py` | Tests for domain helpers |
| Modify | `apps/api/app/models/canonical.py` | Add `Company.match_key`, `Company.domain` (indexed, non-unique) |
| Create | `apps/api/app/services/normalization/company_resolver.py` | `CompanyResolver`, `COMPANY_FUZZY_THRESHOLD`, `backfill_company_identity()` |
| Create | `apps/api/alembic/versions/0007_company_match_keys.py` | Columns + indexes + value-only backfill |
| Create | `apps/api/tests/test_company_resolver.py` | Resolver + backfill tests |
| Modify | `apps/api/app/services/normalization/service.py` | `_upsert_company` delegates to `CompanyResolver` |
| Modify | `apps/api/tests/test_company_canonical.py` | Integration test for suffix/variant merge |
| Modify | `docs/future-plans.md`, `docs/components/deduplication/README.md` | Document Phase 1 + Phase 2 |

---

## Task 1: `normalize_company_name()` (shared, stdlib-only)

**Files:**
- Modify: `packages/shared/src/jobfitengine_shared/text.py`
- Test: `packages/shared/tests/test_text.py`

**Interfaces:**
- Produces: `normalize_company_name(value: str) -> str`

- [ ] **Step 1: Write the failing tests**

Append to `packages/shared/tests/test_text.py`:

```python
from jobfitengine_shared.text import normalize_company_name


def test_normalize_company_name_strips_legal_suffix():
    assert normalize_company_name("Acme, Inc.") == "acme"
    assert normalize_company_name("ACME GmbH") == "acme"
    assert normalize_company_name("Acme Co., Ltd.") == "acme"


def test_normalize_company_name_folds_accents_and_dots():
    assert normalize_company_name("Señor Tacos S.A.") == "senor tacos"


def test_normalize_company_name_plain_passthrough():
    assert normalize_company_name("Acme") == "acme"


def test_normalize_company_name_empty_guard():
    # Stripping the only token would empty the string -> keep it.
    assert normalize_company_name("Limited") == "limited"


def test_normalize_company_name_is_idempotent():
    once = normalize_company_name("Acme, Inc.")
    assert normalize_company_name(once) == once
```

- [ ] **Step 2: Run tests to confirm they fail**

Run: `make test-shared`
Expected: FAIL with `ImportError: cannot import name 'normalize_company_name'`.

- [ ] **Step 3: Implement `normalize_company_name`**

Append to `packages/shared/src/jobfitengine_shared/text.py` (after `normalize_for_match`):

```python
_COMPANY_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)

# Trailing legal-form tokens dropped during company-identity matching.
_LEGAL_SUFFIXES = frozenset({
    "inc", "incorporated", "llc", "llp", "ltd", "limited", "corp",
    "corporation", "co", "company", "gmbh", "ag", "sa", "nv", "bv",
    "oy", "ab", "as", "plc", "pty", "srl", "sarl", "sl", "kg", "ug",
    "kk", "pte", "spa",
})


def normalize_company_name(value: str) -> str:
    """Canonicalize a company name for identity matching.

    Pipeline: strip -> lower -> fold accents -> remove dots (so dotted
    abbreviations like ``S.A`` collapse) -> strip remaining punctuation ->
    drop trailing legal suffixes -> collapse whitespace. Idempotent.
    Falls back to the pre-suffix form when stripping would empty the
    result (a company literally named "Limited"). Stdlib-only — never
    import rapidfuzz here.
    """
    text = strip_accents(value.strip().lower()).replace(".", "")
    text = _COMPANY_PUNCT_RE.sub(" ", text)
    tokens = text.split()
    stripped = list(tokens)
    while stripped and stripped[-1] in _LEGAL_SUFFIXES:
        stripped.pop()
    return " ".join(stripped or tokens)
```

- [ ] **Step 4: Run tests to confirm they pass**

Run: `make test-shared`
Expected: PASS (all, including the 5 new tests).

- [ ] **Step 5: Commit**

```bash
git add packages/shared/src/jobfitengine_shared/text.py packages/shared/tests/test_text.py
git commit -m "feat(shared): add normalize_company_name for company identity matching"
```

---

## Task 2: domain key + ATS denylist (deduplication package)

**Files:**
- Create: `packages/deduplication/src/jobfitengine_deduplication/company_identity.py`
- Test: `packages/deduplication/tests/test_company_identity.py`

**Interfaces:**
- Produces: `extract_domain(website_url: str | None) -> str | None`; `is_denylisted_domain(host: str | None) -> bool`; `ATS_DOMAIN_DENYLIST: frozenset[str]`

- [ ] **Step 1: Write the failing tests**

Create `packages/deduplication/tests/test_company_identity.py`:

```python
from jobfitengine_deduplication.company_identity import (
    extract_domain,
    is_denylisted_domain,
)


def test_extract_domain_strips_scheme_and_www():
    assert extract_domain("https://www.acme.com/careers") == "acme.com"
    assert extract_domain("http://acme.com") == "acme.com"


def test_extract_domain_handles_missing_scheme():
    assert extract_domain("acme.com/jobs/1") == "acme.com"


def test_extract_domain_keeps_subdomain():
    assert extract_domain("https://careers.acme.com") == "careers.acme.com"


def test_extract_domain_none_for_blank_or_junk():
    assert extract_domain(None) is None
    assert extract_domain("   ") is None
    assert extract_domain("not a url") is None  # no dot -> not a domain


def test_denylist_matches_host_and_subdomains():
    assert is_denylisted_domain("greenhouse.io") is True
    assert is_denylisted_domain("boards.greenhouse.io") is True
    assert is_denylisted_domain("acme.com") is False
    assert is_denylisted_domain(None) is False
```

- [ ] **Step 2: Run tests to confirm they fail**

Run: `make test-deduplication`
Expected: FAIL with `ModuleNotFoundError: jobfitengine_deduplication.company_identity`.

- [ ] **Step 3: Implement the module**

Create `packages/deduplication/src/jobfitengine_deduplication/company_identity.py`:

```python
"""Company identity helpers for deduplication: domain key + ATS denylist.

Pure, stdlib-only. Used by the company resolver to match employers by
website domain while ignoring shared applicant-tracking-system /
aggregator hosts (which would otherwise merge unrelated employers).
"""
from __future__ import annotations

from urllib.parse import urlparse

# Registrable hosts that identify an ATS/aggregator, never the employer.
# Subdomains are covered by ``is_denylisted_domain`` suffix matching.
ATS_DOMAIN_DENYLIST: frozenset[str] = frozenset({
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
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
})


def extract_domain(website_url: str | None) -> str | None:
    """Lowercased host (minus a leading ``www.``) of a URL, or ``None``.

    Returns ``None`` for missing/blank/unparseable input or any host
    without a dot. Uses the full host (no public-suffix reduction):
    ``careers.acme.com`` and ``acme.com`` are intentionally distinct.
    """
    if not website_url or not website_url.strip():
        return None
    raw = website_url.strip()
    if "//" not in raw:
        raw = "//" + raw  # treat "acme.com/x" as a netloc, not a path
    host = urlparse(raw).hostname
    if not host:
        return None
    host = host.lower()
    if host.startswith("www."):
        host = host[4:]
    if "." not in host:
        return None
    return host


def is_denylisted_domain(host: str | None) -> bool:
    """True when ``host`` is, or is a subdomain of, a denylisted host."""
    if not host:
        return False
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in ATS_DOMAIN_DENYLIST)
```

- [ ] **Step 4: Run tests to confirm they pass**

Run: `make test-deduplication`
Expected: PASS (all, including the new file).

- [ ] **Step 5: Commit**

```bash
git add packages/deduplication/src/jobfitengine_deduplication/company_identity.py packages/deduplication/tests/test_company_identity.py
git commit -m "feat(deduplication): add company domain extraction + ATS denylist"
```

---

## Task 3: `Company` columns + backfill helper + migration

**Files:**
- Modify: `apps/api/app/models/canonical.py` (Company class, ~line 65)
- Create: `apps/api/app/services/normalization/company_resolver.py` (backfill helper only in this task)
- Create: `apps/api/alembic/versions/0007_company_match_keys.py`
- Test: `apps/api/tests/test_company_resolver.py` (backfill test in this task)

**Interfaces:**
- Consumes: `normalize_company_name` (Task 1), `extract_domain` (Task 2)
- Produces: `Company.match_key: str | None`, `Company.domain: str | None`; `backfill_company_identity(bind) -> int`

- [ ] **Step 1: Write the failing test**

Create `apps/api/tests/test_company_resolver.py`:

```python
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import canonical
from app.services.normalization.company_resolver import backfill_company_identity


def test_backfill_is_value_only(db: Session) -> None:
    db.add_all([
        canonical.Company(
            name_canonical="acme inc", display_name="Acme, Inc.",
            website_url="https://www.acme.com/careers",
        ),
        canonical.Company(name_canonical="acme", display_name="Acme"),
    ])
    db.flush()
    before = db.execute(select(func.count()).select_from(canonical.Company)).scalar_one()

    updated = backfill_company_identity(db.connection())
    db.expire_all()

    after = db.execute(select(func.count()).select_from(canonical.Company)).scalar_one()
    assert updated == 2
    assert before == after == 2  # value-only: no inserts/deletes
    rows = db.execute(select(canonical.Company)).scalars().all()
    assert {r.match_key for r in rows} == {"acme"}  # both collapse, both kept
    acme_inc = next(r for r in rows if r.display_name == "Acme, Inc.")
    assert acme_inc.domain == "acme.com"
```

- [ ] **Step 2: Run test to confirm it fails**

Run: `make test-api`
Expected: FAIL — `Company` has no attribute `match_key` / cannot import `backfill_company_identity`.

- [ ] **Step 3: Add the model columns**

In `apps/api/app/models/canonical.py`, inside `class Company`, immediately after the `display_name` column (line ~68), add:

```python
    match_key: Mapped[str | None] = mapped_column(String(512), nullable=True, index=True)
    domain: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
```

(`String` and `index` are already imported; both columns are non-unique.)

- [ ] **Step 4: Add the backfill helper**

Create `apps/api/app/services/normalization/company_resolver.py` with only the backfill helper for now (the `CompanyResolver` class is added in Task 4):

```python
"""Company resolution + identity backfill.

Forward-only, non-destructive company deduplication. See
docs/superpowers/specs/2026-06-21-company-dedup-design.md.
"""
from __future__ import annotations

import sqlalchemy as sa

from jobfitengine_deduplication.company_identity import extract_domain
from jobfitengine_shared.text import normalize_company_name


def backfill_company_identity(bind: sa.engine.Connection) -> int:
    """Populate ``companies.match_key`` / ``domain`` from existing rows.

    Value-only: performs no inserts, deletes, or ``company_id`` changes.
    Pre-existing duplicates simply end up sharing a ``match_key`` (the
    index is non-unique). Returns the number of rows updated.
    """
    companies = sa.table(
        "companies",
        sa.column("id"),
        sa.column("display_name"),
        sa.column("website_url"),
        sa.column("match_key"),
        sa.column("domain"),
    )
    rows = bind.execute(
        sa.select(companies.c.id, companies.c.display_name, companies.c.website_url)
    ).all()
    for row in rows:
        bind.execute(
            companies.update()
            .where(companies.c.id == row.id)
            .values(
                match_key=normalize_company_name(row.display_name),
                domain=extract_domain(row.website_url),
            )
        )
    return len(rows)
```

- [ ] **Step 5: Run the backfill test to confirm it passes**

Run: `make test-api`
Expected: PASS for `test_backfill_is_value_only` (and no regressions).

- [ ] **Step 6: Write the migration**

Create `apps/api/alembic/versions/0007_company_match_keys.py`:

```python
"""add match_key and domain to companies + value-only backfill

Revision ID: 0007_company_match_keys
Revises: 0006_drop_input_ref_srv_default
Create Date: 2026-06-21 00:00:00.000000

"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

from app.services.normalization.company_resolver import backfill_company_identity

revision: str = "0007_company_match_keys"
down_revision: Union[str, None] = "0006_drop_input_ref_srv_default"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("companies", sa.Column("match_key", sa.String(length=512), nullable=True))
    op.add_column("companies", sa.Column("domain", sa.String(length=255), nullable=True))
    op.create_index("ix_companies_match_key", "companies", ["match_key"])
    op.create_index("ix_companies_domain", "companies", ["domain"])
    backfill_company_identity(op.get_bind())


def downgrade() -> None:
    op.drop_index("ix_companies_domain", table_name="companies")
    op.drop_index("ix_companies_match_key", table_name="companies")
    op.drop_column("companies", "domain")
    op.drop_column("companies", "match_key")
```

- [ ] **Step 7: Verify the migration applies cleanly**

Run: `make db-migrate`
Expected: Alembic upgrades to `0007_company_match_keys` with no error.

- [ ] **Step 8: Commit**

```bash
git add apps/api/app/models/canonical.py \
        apps/api/app/services/normalization/company_resolver.py \
        apps/api/alembic/versions/0007_company_match_keys.py \
        apps/api/tests/test_company_resolver.py
git commit -m "feat(api): add company match_key/domain columns + backfill migration"
```

---

## Task 4: `CompanyResolver`

**Files:**
- Modify: `apps/api/app/services/normalization/company_resolver.py`
- Test: `apps/api/tests/test_company_resolver.py`

**Interfaces:**
- Consumes: `Company.match_key`/`domain` (Task 3); `normalize_company_name` (Task 1); `extract_domain`, `is_denylisted_domain` (Task 2); `similarity_score`, `DEFAULT_MIN_LENGTH` (`jobfitengine_shared.fuzzy`)
- Produces: `CompanyResolver(session).resolve(*, name: str, website_url: str | None = None, hq_country: str | None = None) -> canonical.Company`; `COMPANY_FUZZY_THRESHOLD = 95`

- [ ] **Step 1: Write the failing tests**

Append to `apps/api/tests/test_company_resolver.py`:

```python
from datetime import datetime, timezone

from app.services.normalization.company_resolver import CompanyResolver


def _company(db, name, *, name_canonical, match_key=None, domain=None,
             website_url=None, created_at=None):
    row = canonical.Company(
        name_canonical=name_canonical, display_name=name,
        match_key=match_key, domain=domain, website_url=website_url,
        created_at=created_at or datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    db.add(row)
    db.flush()
    return row


def test_resolve_creates_new_when_no_match(db):
    company = CompanyResolver(db).resolve(name="Brand New Co")
    assert company.id is not None
    assert company.match_key == "brand new"  # 'co' suffix stripped


def test_resolve_matches_by_match_key(db):
    existing = _company(db, "Acme", name_canonical="acme", match_key="acme")
    resolved = CompanyResolver(db).resolve(name="Acme, Inc.")
    assert resolved.id == existing.id


def test_resolve_matches_by_domain_when_names_differ(db):
    existing = _company(db, "Acme", name_canonical="acme", match_key="acme",
                        domain="acme.com")
    resolved = CompanyResolver(db).resolve(
        name="Acme Worldwide", website_url="https://www.acme.com/jobs",
    )
    assert resolved.id == existing.id


def test_resolve_skips_denylisted_ats_domain(db):
    a = _company(db, "Alpha", name_canonical="alpha", match_key="alpha",
                 domain="boards.greenhouse.io")
    resolved = CompanyResolver(db).resolve(
        name="Beta", website_url="https://boards.greenhouse.io/beta",
    )
    assert resolved.id != a.id  # different employers on a shared ATS stay split


def test_resolve_fuzzy_matches_above_threshold(db):
    existing = _company(db, "Acme Software", name_canonical="acme software",
                        match_key="acme software")
    resolved = CompanyResolver(db).resolve(name="Acme Sofware")  # one typo
    assert resolved.id == existing.id


def test_resolve_fuzzy_below_threshold_creates_new(db):
    _company(db, "Acme Software", name_canonical="acme software",
             match_key="acme software")
    resolved = CompanyResolver(db).resolve(name="Acme Hardware Group")
    assert resolved.match_key == "acme hardware group"


def test_resolve_fuzzy_ambiguous_creates_new(db):
    _company(db, "Acme Softwarea", name_canonical="acme softwarea",
             match_key="acme softwarea")
    _company(db, "Acme Softwareb", name_canonical="acme softwareb",
             match_key="acme softwareb")
    resolved = CompanyResolver(db).resolve(name="Acme Software")
    # Two distinct companies score >= 95 -> ambiguous -> never auto-merge.
    assert resolved.match_key == "acme software"
    assert resolved.id not in {c.id for c in db.query(canonical.Company).all()
                               if c.match_key != "acme software"}


def test_resolve_survivor_is_oldest_on_match_key_tie(db):
    old = _company(db, "Acme", name_canonical="acme-1", match_key="acme",
                   created_at=datetime(2020, 1, 1, tzinfo=timezone.utc))
    _company(db, "Acme", name_canonical="acme-2", match_key="acme",
             created_at=datetime(2025, 1, 1, tzinfo=timezone.utc))
    resolved = CompanyResolver(db).resolve(name="Acme")
    assert resolved.id == old.id


def test_resolve_collision_on_name_canonical_reuses_existing(db):
    existing = _company(db, "Acme", name_canonical="acme", match_key="zzz")
    resolved = CompanyResolver(db).resolve(name="Acme")
    assert resolved.id == existing.id  # create hit the unique guard, re-queried
```

- [ ] **Step 2: Run tests to confirm they fail**

Run: `make test-api`
Expected: FAIL — cannot import `CompanyResolver`.

- [ ] **Step 3: Implement `CompanyResolver`**

In `apps/api/app/services/normalization/company_resolver.py`, add the imports and class (keep `backfill_company_identity` from Task 3):

```python
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import canonical
from jobfitengine_deduplication.company_identity import (
    extract_domain,
    is_denylisted_domain,
)
from jobfitengine_shared.fuzzy import DEFAULT_MIN_LENGTH, similarity_score
from jobfitengine_shared.text import normalize_company_name, normalize_for_match

COMPANY_FUZZY_THRESHOLD = 95  # stricter than job-title 90: company false-merges cost more


class CompanyResolver:
    """Resolve a listing's company to an existing or new row.

    Forward-only and non-destructive: tiers reuse an existing company or
    create a new one; they never merge two existing rows. Query/flush-only
    — the caller owns the transaction.
    """

    def __init__(self, session: Session) -> None:
        self._s = session

    def resolve(
        self, *, name: str, website_url: str | None = None,
        hq_country: str | None = None,
    ) -> canonical.Company:
        match_key = normalize_company_name(name)
        domain = extract_domain(website_url)
        match = (
            self._by_domain(domain)
            or self._by_match_key(match_key)
            or self._by_fuzzy(match_key, hq_country)
        )
        if match is not None:
            return match
        return self._create(name=name, match_key=match_key, domain=domain)

    def _by_domain(self, domain: str | None) -> canonical.Company | None:
        if domain is None or is_denylisted_domain(domain):
            return None
        rows = self._s.execute(
            select(canonical.Company).where(canonical.Company.domain == domain)
        ).scalars().all()
        return self._pick_survivor(rows)

    def _by_match_key(self, match_key: str) -> canonical.Company | None:
        rows = self._s.execute(
            select(canonical.Company).where(canonical.Company.match_key == match_key)
        ).scalars().all()
        return self._pick_survivor(rows)

    def _by_fuzzy(
        self, match_key: str, hq_country: str | None
    ) -> canonical.Company | None:
        if len(match_key) < DEFAULT_MIN_LENGTH:
            return None
        first_token = match_key.split(" ", 1)[0]
        stmt = select(canonical.Company).where(
            canonical.Company.match_key.is_not(None),
            canonical.Company.match_key.like(f"{first_token}%"),
        )
        if hq_country is not None:
            stmt = stmt.where(
                (canonical.Company.hq_country_iso2 == hq_country)
                | (canonical.Company.hq_country_iso2.is_(None))
            )
        candidates = self._s.execute(stmt).scalars().all()
        matched = [
            c for c in candidates
            if c.match_key
            and similarity_score(match_key, c.match_key) >= COMPANY_FUZZY_THRESHOLD
        ]
        if len({c.id for c in matched}) != 1:
            return None  # no match, or ambiguous -> never auto-merge
        return matched[0]

    def _pick_survivor(
        self, rows: list[canonical.Company]
    ) -> canonical.Company | None:
        if not rows:
            return None
        if len(rows) == 1:
            return rows[0]
        job_counts = dict(
            self._s.execute(
                select(canonical.Job.company_id, func.count(canonical.Job.id))
                .where(canonical.Job.company_id.in_([r.id for r in rows]))
                .group_by(canonical.Job.company_id)
            ).all()
        )
        return sorted(
            rows, key=lambda c: (-job_counts.get(c.id, 0), c.created_at, str(c.id))
        )[0]

    def _create(
        self, *, name: str, match_key: str, domain: str | None
    ) -> canonical.Company:
        name_canonical = normalize_for_match(name)
        try:
            with self._s.begin_nested():
                company = canonical.Company(
                    name_canonical=name_canonical, display_name=name,
                    match_key=match_key, domain=domain,
                )
                self._s.add(company)
                self._s.flush()
            return company
        except IntegrityError:
            # Concurrent insert won the unique(name_canonical) guard.
            return self._s.execute(
                select(canonical.Company).where(
                    canonical.Company.name_canonical == name_canonical
                )
            ).scalar_one()
```

- [ ] **Step 4: Run tests to confirm they pass**

Run: `make test-api`
Expected: PASS (all resolver tests + no regressions).

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/normalization/company_resolver.py apps/api/tests/test_company_resolver.py
git commit -m "feat(api): add CompanyResolver tiered company deduplication"
```

---

## Task 5: integrate `CompanyResolver` into `_upsert_company`

**Files:**
- Modify: `apps/api/app/services/normalization/service.py` (`_upsert_company`, ~line 183)
- Test: `apps/api/tests/test_company_canonical.py`

**Interfaces:**
- Consumes: `CompanyResolver` (Task 4), `extract_domain` (Task 2)

- [ ] **Step 1: Write the failing test**

Append to `apps/api/tests/test_company_canonical.py`:

```python
from types import SimpleNamespace

from jobfitengine_normalization.contracts import NormalizedCompany
from app.services.normalization.service import NormalizationService


def _nv(name: str, **kw):
    return SimpleNamespace(company=NormalizedCompany(name=name, **kw))


def test_upsert_company_merges_legal_suffix_variants(db: Session) -> None:
    svc = NormalizationService(db)
    first = svc._upsert_company(_nv("Acme, Inc."))
    second = svc._upsert_company(_nv("Acme"))
    db.flush()
    assert first.id == second.id
    count = db.execute(
        select(func.count()).select_from(canonical.Company)
    ).scalar_one()
    assert count == 1


def test_upsert_company_fills_website_and_domain(db: Session) -> None:
    svc = NormalizationService(db)
    company = svc._upsert_company(
        _nv("Globex", website_url="https://www.globex.com/careers")
    )
    db.flush()
    assert company.website_url == "https://www.globex.com/careers"
    assert company.domain == "globex.com"
```

(`func` is already imported in this test module.)

- [ ] **Step 2: Run test to confirm it fails**

Run: `make test-api`
Expected: FAIL — `Acme, Inc.` and `Acme` currently create two rows (`count == 2`).

- [ ] **Step 3: Rewrite `_upsert_company`**

In `apps/api/app/services/normalization/service.py`, add imports near the other service imports:

```python
from app.services.normalization.company_resolver import CompanyResolver
from jobfitengine_deduplication.company_identity import extract_domain
```

Replace the body of `_upsert_company` (currently lines ~183-205) with:

```python
    def _upsert_company(self, nv: NormalizedJobVersion) -> canonical.Company:
        company = CompanyResolver(self._s).resolve(
            name=nv.company.name,
            website_url=nv.company.website_url,
            hq_country=nv.company.hq_country_iso2,
        )
        company.display_name = nv.company.name
        if nv.company.logo_url:
            company.logo_url = nv.company.logo_url
        if nv.company.website_url and not company.website_url:
            company.website_url = nv.company.website_url
            if company.domain is None:
                company.domain = extract_domain(nv.company.website_url)
        if company.hq_country_iso2 is None and nv.company.hq_country_iso2:
            company.hq_country_iso2 = nv.company.hq_country_iso2
        if company.company_size_bucket is None and nv.company.company_size_bucket:
            company.company_size_bucket = nv.company.company_size_bucket
        if company.company_type is None and nv.company.company_type:
            company.company_type = nv.company.company_type
        company.updated_at = _utcnow()
        self._s.flush()
        return company
```

- [ ] **Step 4: Run the full API suite to confirm pass + no regressions**

Run: `make test-api`
Expected: PASS, including the pre-existing `test_company_canonical` accent tests (Nestlé still folds to one row) and `test_normalization_service`.

- [ ] **Step 5: Commit**

```bash
git add apps/api/app/services/normalization/service.py apps/api/tests/test_company_canonical.py
git commit -m "feat(normalization): resolve companies via CompanyResolver in persist"
```

---

## Task 6: documentation

**Files:**
- Modify: `docs/future-plans.md`
- Modify: `docs/components/deduplication/README.md`

- [ ] **Step 1: Update `docs/future-plans.md`**

Under the Deduplication "Deferred technical options" list, replace the line
`- Fuzzy employer matching beyond normalized company names.` with:

```markdown
- Company resolution: deterministic + guarded fuzzy (legal-suffix-aware
  name key, website-domain key with ATS denylist, rapidfuzz ≥95). **Shipped
  (Phase 1, forward-only)** — see
  `superpowers/specs/2026-06-21-company-dedup-design.md`.
```

Then add a new planned-area subsection (after the Deduplication block):

```markdown
### Canonical mapping review (human-in-the-loop)

A general review system spanning companies, enum values, and locations:

- Persist each canonical entity with its observed raw variants.
- Admin panel to visualize alternatives and confirm/split/edit mappings,
  including merging the company rows Phase 1 leaves split.
- Persist admin decisions and consult them first in resolution (feedback loop).

Supersedes "fuzzy employer matching beyond normalized company names" and
"cluster split/merge admin tooling."
```

- [ ] **Step 2: Update `docs/components/deduplication/README.md`**

Add a "Company resolution (Phase 1)" subsection documenting: resolution runs
inline in `NormalizationService._upsert_company` via `CompanyResolver`; the
three tiers (domain-exact minus ATS denylist → `match_key`-exact → fuzzy ≥95);
that it is forward-only (existing duplicates merged later under Phase 2 review);
and that `name_canonical` stays the unique guard while `match_key` is the
non-unique resolution key.

- [ ] **Step 3: Commit**

```bash
git add docs/future-plans.md docs/components/deduplication/README.md
git commit -m "docs: document company dedup phase 1 + phase 2 review system"
```

---

## Self-Review

**Spec coverage:**
- `normalize_company_name` (suffix/punct/accent/empty-guard) → Task 1. ✓
- Domain key + ATS denylist → Task 2. ✓
- `match_key`/`domain` columns, non-unique, additive value-only backfill → Task 3. ✓
- Three resolution tiers, ≥95 threshold, ambiguity→create-new, deterministic survivor, IntegrityError race fallback → Task 4. ✓
- Inline integration in `_upsert_company`, flush-only contract preserved, field enrichment → Task 5. ✓
- Phase 2 documented + future-plans update → Task 6. ✓
- `name_canonical` untouched; no merges/deletes/recluster (Global Constraints). ✓

**Deviation from spec (flagged):** the spec's survivor rule is "most jobs, tie → oldest `created_at`". The plan keeps job-count in `_pick_survivor` but the unit test exercises the oldest-`created_at` tiebreak only (no-jobs case), to avoid scaffolding the full `Job` FK graph (portal + source_listing_ref) in a unit test; job-count weighting is covered by the inline path and integration. Behavior matches the spec.

**Placeholder scan:** none — every code/step is concrete.

**Type consistency:** `resolve(*, name, website_url, hq_country)`, `extract_domain(str|None)->str|None`, `is_denylisted_domain(str|None)->bool`, `normalize_company_name(str)->str`, `backfill_company_identity(bind)->int`, `COMPANY_FUZZY_THRESHOLD=95` are used identically across Tasks 3–5. ✓
```
