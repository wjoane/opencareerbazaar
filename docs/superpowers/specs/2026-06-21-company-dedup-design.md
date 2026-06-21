# Company deduplication: deterministic + guarded fuzzy resolution

**Date:** 2026-06-21
**Status:** Approved

---

## Context

Company identity is currently resolved in `NormalizationService._upsert_company`
(`apps/api/app/services/normalization/service.py`). It is a single-tier exact match
on `companies.name_canonical`, where `name_canonical = normalize_for_match(name)`
(`strip → lower → fold accents → collapse whitespace`,
`packages/shared/src/jobfitengine_shared/text.py`). The column has a unique index.

This splits the same employer across rows whenever the source name differs even
slightly — `Acme, Inc.`, `Acme Inc`, and `Acme` become three companies. That
directly caps cross-portal **job** clustering, because the job dedup
`FuzzyTitleTier` blocks candidates on `(jobs.company_id, primary_country)`
(`apps/api/app/services/deduplication/matchers.py`): jobs under different
`company_id`s are never compared by the fuzzy-title tier.

"Fuzzy employer matching beyond normalized company names" is an existing deferred
item (`docs/future-plans.md`).

### Decision summary

- **Phase 1 (this spec):** deterministic + **guarded** fuzzy company resolution,
  **forward-only** and **non-destructive** — it improves resolution of newly
  ingested/updated listings without merging or rewriting any existing rows.
- **Phase 2 (deferred, documented below):** a general human-in-the-loop
  *canonical-mapping review* system spanning companies, enums, and locations.
  Merging the companies already split in the database happens there, under review.

### Goals / non-goals (Phase 1)

- Stop creating new duplicate companies for trivially different names and
  same-domain variants.
- Reuse the existing `jobfitengine_shared.fuzzy` surface; add no new dependency.
- Do **not** merge existing duplicate rows, rewrite `Job.company_id`, trigger
  reclustering, populate `website_url`, or touch enum/location resolution.

---

## The constraint that shapes the design (the crux)

`name_canonical` is **unique** and is the current match key. Simply making the
normalizer stronger and recomputing the column in place is **not** forward-only:
two existing rows (`acme inc`, `acme`) would both collapse to `acme` and violate
the unique constraint, which forces a row *merge* — the destructive backfill we
are deferring to Phase 2.

The design therefore **separates the resolution key from the stored unique key**:

- `name_canonical` keeps its exact current definition and unique index, for **all**
  rows. It is no longer used for matching; it survives only as a backward-compatible
  insert/race guard. Its values are never recomputed.
- A new **non-unique** `match_key` column holds the stronger normalization.
  Duplicates in this column are *allowed* — that is precisely what lets the
  already-split rows coexist until Phase 2.

Net effect: we **stop growing** the duplication without collapsing what already
exists. Purely additive; no deletes, no `company_id` rewrites.

---

## Architecture

### Resolution order

`CompanyResolver.resolve(name, website_url, hq_country)` walks tiers; the first
non-empty tier wins. Every tier resolves an incoming listing to an
existing-or-new `Company`; none merges two existing rows.

```
1. domain exact      website_url → host (minus www), excluding ATS denylist
2. match_key exact   normalize_company_name(name)
3. guarded fuzzy     rapidfuzz similarity ≥ 95 within a blocked candidate set
   else → create new Company
```

### Components

| Layer | File | Change |
|---|---|---|
| Name normalization (pure, stdlib) | `packages/shared/.../text.py` | Add `normalize_company_name()` |
| Domain key + denylist (pure) | `packages/deduplication/.../company_identity.py` | Add `extract_domain()` + `ATS_DOMAIN_DENYLIST` |
| ORM model | `apps/api/app/models/canonical.py` | Add `match_key`, `domain` (both indexed, non-unique) |
| Migration | `apps/api/alembic/versions/0007_company_match_keys.py` (down_revision `0006_drop_input_ref_srv_default`) | Add columns + indexes + additive value backfill |
| Resolver (SQLAlchemy) | `apps/api/app/services/normalization/company_resolver.py` | New `CompanyResolver` |
| Integration | `apps/api/app/services/normalization/service.py` | `_upsert_company` delegates to `CompanyResolver` |

The pure/orchestration split mirrors job dedup: pure helpers live in `packages/`,
the SQLAlchemy-querying matcher lives in `apps/api` (as `TieredMatcher` does).

---

## Detailed design

### 1. `normalize_company_name()` (shared, stdlib-only)

Sits beside `normalize_for_match`; imports nothing beyond the standard library
(must not pull in rapidfuzz). Pipeline:

```
strip → lower → fold accents → strip punctuation → drop trailing legal suffixes → collapse whitespace
```

- **Legal suffixes** are a curated, extensible set matched only as *trailing*
  tokens: `inc, incorporated, llc, l.l.c, ltd, limited, corp, corporation, co,
  company, gmbh, ag, sa, s.a, nv, n.v, bv, b.v, oy, ab, plc, pty, srl, sarl, sl,
  kg, ug, kk, pte`. Punctuation is removed before suffix matching so `Inc.`
  matches `inc`.
- **Empty-result guard:** if suffix/punctuation stripping would yield an empty
  string (a company literally named e.g. "Limited"), fall back to the pre-strip
  normalized form.
- `normalize_for_match` is unchanged; other callers keep their behavior.

Worked examples: `Acme, Inc.` → `acme`; `ACME GmbH` → `acme`;
`Señor Tacos S.A.` → `senor tacos`.

### 2. Domain key + ATS denylist (deduplication package, pure)

`extract_domain(website_url) -> str | None`: parse the URL, take the lowercased
host with a leading `www.` removed; return `None` when absent/unparseable.

- v1 deliberately uses the **full host minus `www.`** as the key (no Public
  Suffix List, no new dependency). Known limitation: subdomains do not collapse
  (`careers.acme.com` ≠ `acme.com`). Proper registrable-domain extraction (e.g.
  `tldextract`) is a documented future enhancement, not Phase 1.
- **`ATS_DOMAIN_DENYLIST`** — hosts that identify an applicant-tracking system or
  aggregator, never the employer: `greenhouse.io, boards.greenhouse.io, lever.co,
  jobs.lever.co, ashbyhq.com, jobs.ashbyhq.com, workable.com, recruitee.com,
  bamboohr.com, smartrecruiters.com, breezy.hr, workday.com, myworkdayjobs.com,
  teamtailor.com, personio.com, …`. The domain tier is **skipped** when the host
  matches (suffix-aware) the denylist — otherwise every unrelated employer on a
  shared ATS host would merge. Denylisted hosts fall through to the name tiers.

### 3. Data model (additive migration)

Add to `companies`, both `nullable=True`, `index=True`, **not unique**:

- `match_key: str | None` — `normalize_company_name(display_name)`.
- `domain: str | None` — `extract_domain(website_url)`.

The Alembic revision: (a) adds the two columns and their indexes; (b) runs a
**value-only** backfill that iterates existing rows in Python (batched), setting
`match_key`/`domain` from each row's `display_name`/`website_url`. It performs
**no** inserts, deletes, or `company_id` updates — pre-existing duplicates simply
end up sharing a `match_key`, which the non-unique index allows. A test asserts
the row count is unchanged across the migration.

`name_canonical` (definition, values, unique index) is untouched.

### 4. `CompanyResolver`

Stateless, query/flush-only, constructed with the session (mirrors
`TieredMatcher`); owns no transaction. `resolve(...)` returns the chosen `Company`
(existing or newly added-and-flushed).

- **Tier 1 — domain exact:** if `extract_domain(website_url)` is non-`None` and
  not denylisted, select companies with that `domain`.
- **Tier 2 — match_key exact:** select companies with `match_key ==
  normalize_company_name(name)`.
- **Tier 3 — guarded fuzzy:** candidate set = existing companies sharing the
  first token of `match_key` (and same non-null `hq_country_iso2` when both are
  present), gated by `min_length`; keep candidates with `similarity_score(...) ≥
  95` (stricter than the job-title `90`, since company false-merges cost more —
  threshold is a module constant).

**Ambiguity / survivor rules.** Tiers 1–2 may return several rows (pre-existing
dups); pick a deterministic survivor: most jobs, tie → oldest `created_at`, tie →
lowest `id`. Tier 3 is stricter: if **more than one distinct** company is above
threshold, **do not auto-merge** — fall through to create-new (safety over
recall). No tier match → create a new `Company`, setting `name_canonical`
(via `normalize_for_match`, unchanged), `match_key`, and `domain`.

### 5. Integration into `_upsert_company`

`_upsert_company` delegates resolution to `CompanyResolver`, then keeps its
current side effects on the resolved row (refresh `display_name`,
`logo_url`, `updated_at`) and the flush-only/caller-commits contract. No new
Celery stage; resolution stays inline/synchronous during normalization persist,
exactly as today.

### 6. Failure & edge handling

- **Race:** concurrent inserts of the same new company collide on the existing
  `unique(name_canonical)` guard; catch `IntegrityError`, re-query by
  `name_canonical`, reuse the winner.
- **Blank name:** unchanged — the existing "Unknown" company path applies.
- **Missing/denylisted domain:** skip Tier 1; name tiers carry resolution.
- **`website_url` populated for few portals today:** acceptable — Tier 1 is a
  bonus on top of the name tiers, which do the bulk of the work.

---

## Testing (deterministic, no live services)

Extend `apps/api/tests/test_company_canonical.py`; add
`apps/api/tests/test_company_resolver.py` and a shared-package test for
`normalize_company_name`.

- **Normalization:** legal-suffix/punctuation/accent cases; empty-result guard.
- **Domain:** parsing (`https://www.acme.com/careers` → `acme.com`); two distinct
  employers on `boards.greenhouse.io` stay separate (denylist).
- **Tiers:** domain exact; match_key exact; fuzzy boundary (94 → no match,
  95 → match); fuzzy ambiguity (two distinct ≥95) → create-new, no merge.
- **Survivor selection:** most-jobs / oldest tie-break for pre-existing dups.
- **Race:** `IntegrityError` path re-queries and reuses.
- **Migration:** backfill is value-only — `companies` row count unchanged.

---

## Phase 2 (deferred — documented, not built here)

A general **canonical-mapping review** system, also recorded in
`docs/future-plans.md`:

- **Variant persistence:** for each canonical entity (company, and later enum
  value and location), persist the canonical record together with every observed
  raw variant that resolved to it.
- **Admin panel:** visualize a canonical entity and its variant alternatives;
  confirm, split, or edit the mappings — including merging the company rows that
  Phase 1 deliberately leaves split.
- **Decision store + feedback loop:** persist admin decisions (confirmed merges,
  forced splits, alias → canonical mappings) and have the resolvers consult them
  **first** on subsequent runs, so human judgments are durable and override the
  algorithmic tiers.

This supersedes the existing deferred notes "fuzzy employer matching beyond
normalized company names" and "cluster split/merge admin tooling"
(`docs/future-plans.md`), and is the home for merging already-existing duplicate
companies and for any reclustering their merges imply.

---

## Non-goals (Phase 1)

- Merging existing duplicate company rows; rewriting `Job.company_id`; reclustering.
- Public-suffix-aware registrable-domain extraction (full-host key for now).
- Populating `company.website_url` from sources.
- Enum or location resolvers, the variant store, the admin panel, and the
  decision feedback loop — all Phase 2.
- Changing `name_canonical`'s definition or unique index.
