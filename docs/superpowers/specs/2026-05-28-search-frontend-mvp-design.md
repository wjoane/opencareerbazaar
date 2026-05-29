# Search Frontend MVP — Design Spec

**Date:** 2026-05-28
**Status:** Approved

## Overview

Replace the placeholder Next.js page (`apps/web`) with an MVP search experience that browses the cluster catalog already exposed by the cluster-search API (`POST /api/v1/clusters/search`, `GET /api/v1/clusters/{id}`).

In scope for this iteration:

- A home page that lists the latest clusters (sorted by date by default, no filters applied).
- A primary filter bar with four always-visible filters and a "More filters" sheet for the remaining filters.
- A cluster detail surface that renders as a fullscreen overlay when navigated from the list and as a full page when opened directly (Next.js intercepting routes).
- Source/apply links on the detail page, each with its source portal's icon.
- Stub pages for the common content surfaces seen on similar portals (About, How it works, FAQ, Contact, Privacy, Terms, Cookies, For employers, plus auth stubs for Sign in / Sign up / Reset password).
- Responsive layout for mobile and desktop.

This spec also lists three additive backend changes the frontend depends on: portal icons in `portals.yml` and `ingestion_portals`, a new `skills_exclude` filter, and a new `exclude_unknown` filter.

Deferred work — including the row/card/table view switcher, free-text search, dark mode, authentication, a `/portals` source-list page, the "show N matching jobs" live count, i18n, and live WebSocket updates of new clusters — is enumerated in the *Deferred / out of scope* section below.

## Architecture

Single Next.js app under `apps/web` using the App Router. Filter, sort, and pagination state lives entirely in the URL query string. The home page is a React Server Component that parses the URL, prefetches the first page from the API, and dehydrates the result into a client `<ClusterList>`. The client component is the only component that mutates URL state (via `router.replace`) and re-queries through TanStack Query keyed on the parsed filter object. Cluster detail is reached via Next.js intercepting routes: a parallel `@modal` slot renders the same `<ClusterDetail>` body as a fullscreen overlay when navigated from the list, while a direct URL hit renders the same component as a standalone page.

### Stack additions

- `shadcn/ui` (Radix primitives: `Button`, `Dialog`, `Sheet`, `Popover`, `Select`, `Slider`, `Badge`, `Skeleton`, `Tooltip`, `Combobox`).
- `lucide-react` for icons.
- `clsx` + `tailwind-merge` (shadcn convention).
- `react-markdown` with `remark-gfm` and `rehype-sanitize` for the cluster description.
- `next-themes` for dark-mode plumbing (toggle not exposed in MVP).
- No new state library — TanStack Query + URL search params suffice.

`zod` (already a dependency) parses URL search params into typed filter state.

### Route tree

```text
apps/web/src/app/
├── layout.tsx                   # html/body, fonts, QueryClientProvider, ThemeProvider
├── page.tsx                     # "/" — RSC, parses URL state, prefetches page 1
├── @modal/
│   ├── default.tsx              # renders null
│   └── (.)jobs/[id]/page.tsx    # intercepted overlay variant of cluster detail
├── jobs/[id]/page.tsx           # direct-link / new-tab variant of cluster detail
├── about/page.tsx
├── how-it-works/page.tsx
├── faq/page.tsx
├── contact/page.tsx
├── privacy/page.tsx
├── terms/page.tsx
├── cookies/page.tsx
├── for-employers/page.tsx
└── auth/
    ├── sign-in/page.tsx
    ├── sign-up/page.tsx
    └── reset-password/page.tsx
```

All stub pages share a `<StubContent>` component that renders the page title and a short placeholder paragraph.

### Module layout

```text
apps/web/src/
├── app/                              # routes (see above)
├── features/jobs/
│   ├── api.ts                        # typed client for /api/v1/clusters/{search,id}
│   ├── filter-schema.ts              # zod schemas + URL ↔ filter codec
│   └── components/
│       ├── cluster-list.tsx
│       ├── cluster-row.tsx
│       ├── primary-filter-bar.tsx
│       ├── advanced-filters-sheet.tsx
│       ├── pagination-bar.tsx
│       ├── cluster-detail.tsx
│       ├── cluster-detail-overlay.tsx   # wraps cluster-detail in a Dialog
│       └── portal-link.tsx
├── components/
│   ├── ui/                           # shadcn-generated primitives
│   ├── layout/
│   │   ├── header.tsx
│   │   ├── footer.tsx
│   │   └── container.tsx
│   └── theme-provider.tsx
└── lib/
    ├── api-client.ts
    ├── query-client.ts
    ├── format.ts                     # salary, relative dates, country/language labels
    └── countries.ts                  # static ISO-3166-1 alpha-2 + name + flag emoji
```

## Home page (`/`)

### Anatomy

1. **Header (sticky, ~56px).** Wordmark left, `About / How it works / FAQ` center (hidden below `sm`), `Sign in` (ghost) + `Sign up` (primary) right. Mobile collapses center nav into a hamburger that opens a right-side `Sheet` containing the full menu.
2. **Page intro.** `h1` "Latest jobs across portals" + one-line subtitle. No hero image.
3. **Primary filter bar (sticky below header).** Four inline controls on desktop: `Employment type ▾`, `Remote policy ▾`, `Country ▾`, `Seniority ▾`. To the right: `More filters` button with a numeric badge when extra filters are active, and a `Sort ▾` (`Newest` / `Most sources` / `Highest salary`). Below `sm`, the row collapses to `Filters [N]` (opens a bottom sheet with **all** filters) and `Sort ▾`. Active filters render as removable chips on a row below the bar, with a `Clear all` link.
4. **Result count.** `"152 jobs"` left, chips row right.
5. **Cluster list.** Vertical stack of layout-A rows (gap 1.5rem desktop, 1rem mobile).
6. **Pagination bar.** `« first  ‹ prev  1 2 3 … 12  next ›  last »`. Page numbers compress with ellipses around current ±2. Mobile shows only `‹ 3 / 12 ›`.
7. **Footer.** Three columns desktop, one mobile. *Product*: About, How it works, FAQ, For employers. *Legal*: Privacy, Terms, Cookies, Contact. *Sources*: link slot reserved for a future `/portals` source-list page (omitted in MVP — see *Deferred*). Copyright line at the bottom.

### Cluster row (layout A)

| Slot | Content |
|---|---|
| Left | Up to 3 portal icons stacked, overlapping with white border, 28px. If `member_count > 3`, the 4th slot becomes a `+N` circle. |
| Middle | **Title** (bold, single line, truncated). Chip row: `employment_type`, `remote_policy`, `seniority`, top country (ISO-2 + flag). Chips with `null` values are omitted. |
| Right | Salary (e.g. `€70k – €95k / yr`) bold, then `{member_count} sources · {relative_posted}` muted. Right-aligned. Below `sm`, this column drops below the middle column. |
| Whole row | `<Link href="/jobs/[id]">`. Hover lifts shadow. Cursor pointer. |

### Sorting and filtering

- Sort defaults to `posted_at desc`. Three sort options: `Newest` (`posted_at desc`), `Most sources` (`member_count desc`), `Highest salary` (`salary_min desc`).
- Any filter or sort change calls `router.replace` with the new URL and re-queries through TanStack Query. Page resets to `1` on filter change; sort change preserves the current page.

### Pagination

Numbered pages with `first / prev / next / last` shortcuts. Default page size is `20` (the API default; max 100 still honoured). `offset = (page - 1) * limit` is computed client-side.

### States

- **Loading** (first paint and on filter change): 8 skeleton rows.
- **Empty**: centered message "No jobs match these filters", `Clear all filters` button.
- **Error**: inline alert with retry. The error message never contains raw filter values that could carry user input — log identifiers only.

## Advanced filters sheet

Triggered by the `More filters` button. Right-side `Sheet` on desktop (~440px wide), bottom `Sheet` on mobile (~85vh tall).

### Buffered editing

The sheet is **buffered**: edits update local form state, not the URL. Footer buttons:

- `Apply` — writes to URL, refetches, closes.
- `Clear all` — resets buffer to empty.
- Closing without `Apply` (Esc, click outside, X) discards changes; the X has a tooltip warning when the buffer is dirty.

The primary filter bar's four fields are also editable inside the sheet so the popup is a complete filter surface. This keeps mobile (where the primary bar is hidden behind the `Filters [N]` button) at parity with desktop.

### Live count preview

The `Apply` button label reads `Show {count} jobs` when the count differs from the currently applied filters. The count comes from a debounced (300ms) `POST /api/v1/clusters/search` request with `limit: 0`. If load becomes a concern this is dropped to a static `Apply` label.

### Controls

| Group | Control | API field |
|---|---|---|
| Job basics | Employment type (multi-select chips) | `employment_type` |
| | Seniority (multi-select chips) | `seniority` |
| | Contract term (multi-select chips) | `contract_term` |
| Location & work mode | Remote policy (multi-select chips) | `remote_policy` |
| | Country (multi-select combobox; ISO-2 + flag + name) | `country_iso2` |
| | Visa sponsorship (multi-select chips) | `visa_sponsorship` |
| Compensation | Currency (`Select`) | `salary_currency` |
| | Period (`Select`) | `salary_period` |
| | Min / Max numeric inputs side-by-side | `salary_min`, `salary_max` |
| Education | Min level (single-select chips: High school / Associate / Bachelor / Master / PhD) | `education_min` |
| Skills | **Must have** (tag input) | `skills` |
| | **Must not have** (tag input, distinct visual treatment) | `skills_exclude` (new — §10.2) |

### Exclude unknown

Each filter group whose underlying field is nullable on the cluster carries an `Exclude unknown` checkbox below its controls. Effect: when checked, the corresponding dimension is added to the `exclude_unknown` API field, which forces `IS NOT NULL` on that dimension. The checkbox is **disabled** (greyed) when the user has also picked specific values for the same field, because picking values already implies NULL exclusion.

Special cases:

- **Salary** — one checkbox covers all salary fields (cluster must have `salary_min` or `salary_max`).
- **Country** — checked means cluster must have ≥1 location row with non-null `country_iso2`.
- **Skills** — checked means cluster's `skills` array must be non-null and non-empty.

See §10.3 for the exact backend behaviour.

### Validation (client, zod)

- Salary `min ≤ max`. Salary inputs are disabled until **both** `salary_currency` and `salary_period` are set; helper text explains why (matches the API guard).
- Skills tokens are trimmed and lower-cased; empty tokens rejected; a token appearing in both `skills` and `skills_exclude` is rejected with a clear message (the backend repeats this check).
- Country combobox source is the static `lib/countries.ts`.

### Accessibility

Radix focus trap, first focus on the first input, Esc closes with a dirty-buffer warning, full keyboard cycle, every control has a visible `<Label>`. Multi-select chip groups use `role="group"` and `aria-pressed` on each chip.

## Cluster detail (`/jobs/[id]`)

Single column, max-width 880px on desktop, full-bleed on mobile. Sections render conditionally — if the underlying API field is `null` or empty, the section is hidden (no "N/A" rows). The Sources section is always present (a cluster has ≥1 member).

### Sections in order

1. **Title row.** `h1` cluster title. Below it: chip row (`employment_type`, `remote_policy`, `seniority`, `education_min+`). Below that: meta row (salary, primary location, languages summary). Below that: `{member_count} sources · Posted {relative} ({absolute})`. **No company name** in MVP (deferred — see *Deferred*).
2. **Sources.** Always-present section. One row per member:
   - Portal icon (24px, served from `/portal-icons/{filename}`).
   - Portal display name (`portals.yml` `name`).
   - URL hostname (muted).
   - `Apply ↗` button on the right opening `canonical_url` in a new tab with `rel="noopener noreferrer"`.
   - Whole row clickable.
3. **About this role.** Rendered from `description_markdown` via `react-markdown` + `remark-gfm` + `rehype-sanitize`. The sanitizer's allow-list permits headings, paragraphs, lists, links, code; rejects `<script>`, inline event handlers, and `style` attributes. Links inside the description get `target="_blank" rel="noopener nofollow"`.
4. **Compensation details.** Renders salary range with currency and period, plus equity/commission flags. Hidden when no salary data.
5. **Location.** Primary location, additional locations, relocation flag, visa sponsorship flag.
6. **Requirements.** Experience range, education min.
7. **Skills.** Chip cloud.
8. **Languages.** One line per language: name, requirement, CEFR level.

### Overlay vs page

- **Intercepted route** (`@modal/(.)jobs/[id]`): wraps `<ClusterDetail>` in a Radix `Dialog` with `aria-modal`, `bg-background/95 backdrop-blur-sm`. Top bar shows `← Back to results` left and `X` close right. Esc and click-outside close. Internal scroll; the underlying home page does not scroll while the overlay is open. Closing calls `router.back()` and returns to `/`.
- **Direct page** (`/jobs/[id]`): same `<ClusterDetail>`, no overlay chrome. Top bar shows only `← Back to results` linking to `/`.

### States

- **Loading**: skeleton blocks for title, chips, sources block, then a 4-line text skeleton.
- **404**: empty-state with `Go back to results`. Overlay variant uses the same body; closing returns to `/`.
- **Network error**: inline alert + retry.

## Portal icons

### Asset hosting

Icons live as bare files under `apps/web/public/portal-icons/`. Initial commit ships SVGs for the seven demo portals in `portals.example.yml` (`lever`, `ashby`, `realworkfromanywhere`, `workew`, `actiris-brussels`, `weworkremotely`, `remotive`). Each filename is referenced by the matching `portals.yml` entry. See §10.1 for the YAML + DB plumbing.

### Frontend behaviour

`<PortalIcon>` renders an `<img src="/portal-icons/{filename}">` at the requested size (28px on home rows, 24px in the Sources block). When `portal_icon_filename` is `null` **or** the image fails to load (`onError`), it falls back to a circular monogram bubble showing the **first two characters of `portal_name`** (uppercased; e.g. "Lever board (Palantir)" → `LE`, "Ashby" → `AS`, "Workew" → `WO`). The bubble's background colour is derived deterministically from a hash of the portal slug so each portal gets a stable colour.

The home row's 3-icon stack uses the same component; the 4th-position `+N` overflow indicator is rendered by the row, not by `<PortalIcon>`.

## Responsive behaviour

| Breakpoint | Width | Effect |
|---|---|---|
| `<sm` | <640px | Header center nav → hamburger sheet. Primary filter bar collapses to `Filters [N]` + `Sort`. Cluster row meta column drops below the middle column. Footer stacks single-column. Pagination shows only `‹ 3 / 12 ›`. Advanced filters open as a bottom sheet. |
| `sm–lg` | 640–1024px | All four primary filter chips visible. Row layout fully horizontal. Footer 2 columns. |
| `≥lg` | ≥1024px | Full nav. Detail overlay 880px max width, centered. Advanced filters as right-side sheet (440px). Footer 3 columns. |

Touch targets ≥ 44×44px everywhere. The advanced sheet's `Apply` button is full-width and pinned to the bottom on mobile.

## Visual style baseline

- Light-first, neutral palette via Tailwind `slate` (background) + `zinc` (text). Single accent `indigo-600` for primary buttons and links. Border radius `0.75rem` on rows/cards.
- System font stack via Next.js `Inter`. Sizes from Tailwind defaults: h1 `text-2xl`, list rows `text-sm`, detail body `text-base`.
- Dark mode wired through `next-themes` and shadcn tokens. **Toggle not exposed in MVP**; plumbing in place for a later flip.
- Wordmark is `jobfitengine` set in `Inter` with the accent dot — no logo asset to design.

## Configuration

- New env var `NEXT_PUBLIC_API_BASE_URL` (default `http://localhost:8000` in dev). Documented in `.env-example`.
- API client sends `Accept: application/json`. No auth yet.

## Backend changes

The frontend depends on three additive backend changes. Each is small but requires a migration and an API contract bump.

### 10.1 Portal icon plumbing

**`config/portals.yml` schema** — add optional `icon` per portal:

```yaml
portals:
  - id: lever-palantir
    name: Lever board (Palantir)
    icon: lever.svg          # NEW — bare filename
    enabled: true
    ...
```

**Pydantic loader** (`packages/ingestion/.../config.py`) adds `icon: str | None = None` to the portal schema. `extra: forbid` is already enforced. Validate that the filename:

- has no path separators (bare filename),
- ends in `.svg`, `.png`, or `.webp`,
- length ≤ 64.

The loader does not check on-disk presence — that is a build-time concern.

**Alembic migration** adds `icon_filename VARCHAR(64) NULL` to `ingestion_portals`. No data migration; the next portal sync populates it.

**Sync path.** The existing portal sync (loader → DB upsert) is extended to include `icon_filename` in the upsert payload.

**API contract.** `ClusterMemberJob` (in `apps/api/app/schemas/clusters.py`) gains:

```python
class ClusterMemberJob(BaseModel):
    job_id: uuid.UUID
    canonical_url: str
    portal_id: str
    portal_name: str
    portal_icon_filename: str | None    # NEW
```

`ClusterQueryService.get` includes `icon_filename` in the per-portal load. The frontend resolves to `/portal-icons/{filename}`.

### 10.2 `skills_exclude` filter

Mirrors the existing `skills` filter (AND-of-must-not-haves), case-insensitive.

```python
class ClusterFilters(BaseModel):
    skills: list[str] | None = None
    skills_exclude: list[str] | None = None    # NEW
```

**Semantics.** A cluster matches iff its `skills` array contains **none** of `skills_exclude` (case-insensitive). Implementation in `ClusterQueryService._apply_filters`:

- PostgreSQL: `NOT (job_clusters.skills && ARRAY[...]::text[])` (overlap negated).
- SQLite (tests): per-token `NOT (lower(cast(skills as text)) LIKE '%"token"%')`.

A skill listed in both `skills` and `skills_exclude` is rejected at request validation (zod on the frontend; Pydantic `model_validator` on the backend) and returns 422 with a clear message.

### 10.3 `exclude_unknown` filter

Per-field NULL-exclusion.

```python
class ExcludeUnknownField(StrEnum):
    EMPLOYMENT_TYPE = "employment_type"
    SENIORITY = "seniority"
    REMOTE_POLICY = "remote_policy"
    CONTRACT_TERM = "contract_term"
    VISA_SPONSORSHIP = "visa_sponsorship"
    EDUCATION_MIN = "education_min"
    SALARY = "salary"
    COUNTRY = "country"
    SKILLS = "skills"

class ClusterFilters(BaseModel):
    ...
    exclude_unknown: list[ExcludeUnknownField] | None = None    # NEW
```

**SQL applied per field:**

| Field | Predicate |
|---|---|
| simple enums | `job_clusters.<col> IS NOT NULL` |
| `education_min` | `job_clusters.education_min IS NOT NULL` |
| `salary` | `(job_clusters.salary_min IS NOT NULL OR job_clusters.salary_max IS NOT NULL)` |
| `country` | `EXISTS (SELECT 1 FROM job_cluster_locations WHERE cluster_id = job_clusters.id AND country_iso2 IS NOT NULL)` |
| `skills` | Postgres: `skills IS NOT NULL AND array_length(skills, 1) > 0`. SQLite: `length(cast(skills as text)) > 2` (loose proxy used only in tests). |

When a field is **both** value-filtered and listed in `exclude_unknown`, the predicate is still applied; it is a no-op because the value filter already excludes NULLs.

### 10.4 No other contract changes

Sort fields unchanged. Pagination unchanged (offset/limit). All existing filter semantics preserved.

## Testing

### Frontend

Playwright smoke tests under `apps/web/tests/e2e/`:

1. Home loads, lists ≥1 cluster row, shows portal icons, shows result count.
2. Apply an employment-type chip → URL updates, list refetches, chip appears in the active-filters row.
3. Open advanced sheet → toggle `Exclude unknown` on Seniority → Apply → URL contains `exclude_unknown=seniority`.
4. Click a cluster row → URL becomes `/jobs/[id]`, fullscreen overlay opens; Esc closes; URL returns to `/`.
5. Visit `/jobs/[id]` in a fresh tab → standalone page (no overlay chrome).
6. Mobile viewport (Pixel 5 emulation): hamburger opens, filter sheet opens from the bottom, no horizontal scroll.

Vitest + React Testing Library component tests under `apps/web/tests/unit/`:

- `filter-schema.ts`: round-trip URL ↔ filter object for every dimension, plus rejection of overlapping skills.
- `cluster-row.tsx`: renders title, hides null chips, shows `+N` overflow at `member_count > 3`, monogram fallback when `portal_icon_filename` is null.
- `pagination-bar.tsx`: ellipsis logic for current ±2; first/prev/next/last enable/disable correctly.
- `portal-link.tsx`: external `Apply ↗` opens in a new tab with `rel="noopener noreferrer"`.

### Backend

Tests in `apps/api/tests/`:

- `services/test_clusters_search.py` extensions: new cases for `skills_exclude`, `exclude_unknown` (each field), and combinations with existing filters. Postgres + SQLite fixtures (the existing pattern).
- Pydantic schema test for the `skills` ↔ `skills_exclude` overlap rejection.
- Portal-icon sync test: load a `portals.yml` with `icon`, run sync, assert `ingestion_portals.icon_filename` populated; missing `icon` → `NULL`.

## Deferred / out of scope

1. **View switcher** between row layout (A), card grid (B), and dense table (C). Data shape supports all three; no UI hook in MVP.
2. **Free-text search bar** — awaits backend full-text search.
3. **Sign-in / Sign-up / Reset-password flows** — pages exist as stubs only.
4. **Company name on title and detail header** — awaits a company dedup step.
5. **`/portals` source-list page** — footer slot reserved, page deferred.
6. **Dark mode toggle** — plumbing present, toggle not exposed.
7. **i18n** — strings are English literals; no i18n library wired.
8. **Live "show {count} jobs" on Apply** — falls back to static `Apply` if API load becomes a concern.
9. **Live WebSocket updates** — push new clusters to connected clients as the ingestion/normalization/dedup pipeline emits them. Requires a backend WS endpoint (FastAPI `WebSocket`), a Redis pub/sub or similar fan-out from the existing outbox, and a client subscriber that prepends new rows with a "new" badge and a "show {N} new" indicator when the user is scrolled away from the top.

## Risks / open items

- **Portal icon assets.** Seven SVGs are needed (one per portal in `portals.example.yml`). The monogram fallback is computed at runtime from the portal name, so no `default.svg` is shipped. Simple monochrome marks suffice. The plan will include a task for "design or fetch source marks", with fair use only and a single visual size.
- **Description HTML safety.** If any normalizer emits HTML that survives sanitization but renders awkwardly, the schema may need tightening. Mitigated by the strict allow-list and a fixture covering tricky HTML.
- **URL state size.** Many multi-select filters can produce long URLs. Acceptable for MVP; revisit if filter dimensions grow significantly.
