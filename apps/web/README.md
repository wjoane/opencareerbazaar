# Web application

Status: MVP shipped (M6); profile page added (M23).

## What's built

- Home page: cluster feed with a primary filter bar (employment type, remote policy, country, seniority + sort). Below `sm` the bar collapses to a single **Filters [N]** button + sort. Active filters render as removable chips beside the result count, with a **Clear all** control.
- Advanced filters sheet: a complete filter surface — repeats the four primary filters and adds contract term, country, visa, salary, education, and skills (must-have / must-not-have), each with an exclude-unknown checkbox. Right-side sheet on desktop, bottom sheet on mobile. Buffered edits are validated (salary min ≤ max, no skill in both lists) and Apply is blocked with inline errors until valid; only Apply writes to the URL.
- Cluster detail: full job description, sources list with portal icons, compensation, location, requirements, skills, languages. Apply links are restricted to `http(s)`; a 404 shows a not-found state while transient/network errors show a retry.
- Intercepted modal route: clicking a row opens a fullscreen overlay; opening in a new tab renders the standalone page
- `/profile` page (`src/app/profile/`, `src/features/profile/`): upload a
  PDF/DOCX resume, poll while the backend extracts a structured profile
  (`extracting` status auto-refetches every 2s), review/edit the extracted
  data, save manual edits, and retry extraction after a failure. Since M26:
  **finalize** a `ready` profile (confirmation dialog with immutability +
  external-LLM egress disclosure), **duplicate** to iterate, a read-only editor
  once finalized, and a per-profile **match-filter** editor
  (`src/features/matching/`, incl. the language filter). Talks to
  `POST /api/v1/resumes` and the `/api/v1/profiles` routes (incl.
  `finalize`/`duplicate`/`match-filter`).
- `/admin` pipeline dashboard (`src/app/admin/`, `src/features/admin/`,
  M24): read-only monitoring of the discovery → scraping → normalization →
  deduplication → enhancement pipeline. Per-stage status donuts (discovery
  shows both listing lifecycle and run health), optional portal → run
  drilldown, a runs table with page counts, and a new-listings-per-page
  chart. Gated by admin role (M25: role-based session auth); unauthenticated
  users see a login screen. Data auto-refreshes every 10 s. Not linked from
  the public nav.
- Stub pages: About, How it works, FAQ, Contact, Privacy, Terms, Cookies, For employers, Sign in / Sign up / Reset password (auth deferred)

## Stack

- Next.js 15 App Router, React 19
- TypeScript strict
- Tailwind CSS with CSS variables theming
- shadcn/ui (Radix primitives)
- TanStack Query v5 (RSC prefetch + HydrationBoundary)
- Zod-free filter schema (plain TypeScript codec in `filter-schema.ts`)
- `react-markdown` + `rehype-sanitize` for job description rendering
- Recharts for the `/admin` dashboard charts (donuts + bar chart; chosen
  over hand-rolled SVG for tooltips/legends/responsiveness at one
  well-known dependency)
- Vitest + React Testing Library for unit tests
- Playwright for E2E (config present; tests wired in future milestone)

## Directory structure

```
src/
  app/                    # Next.js App Router pages + parallel routes
    @modal/               # Parallel route slot — cluster detail overlay
    jobs/[id]/            # Standalone cluster detail page
    profile/              # Resume upload + profile review/edit page (M23)
    about/ faq/ ...       # Stub content pages
    page.tsx              # Home page (RSC with prefetch)
    layout.tsx            # Root layout — Providers + modal slot
    providers.tsx         # QueryClient + ThemeProvider
  components/
    layout/               # Header, Footer, Container
    ui/                   # shadcn-generated primitives
    stub-content.tsx      # Shared stub page shell
    theme-provider.tsx
  features/profile/
    api.ts                # Typed API client (upload/list/get/patch/extract)
    components/
      upload-card.tsx     # File picker + upload trigger
      status-banner.tsx   # Extraction status (empty/extracting/failed/ready)
      profile-editor.tsx  # Editable form for the extracted ProfileData
  features/jobs/
    api.ts                # Typed API client + all response types
    filter-schema.ts      # URL ↔ FilterState codec, toApiRequest, validateFilters
    filter-options.ts     # Shared enum option lists (DRY across bar + sheet)
    components/
      cluster-list.tsx    # Client component: query, filters, pagination
      cluster-row.tsx     # Home page row with portal icon stack
      cluster-detail.tsx  # Full job detail (used in both overlay and standalone)
      cluster-detail-overlay.tsx
      primary-filter-bar.tsx
      advanced-filters-sheet.tsx
      pagination-bar.tsx
      portal-icon.tsx     # Portal logo with monogram fallback
      portal-link.tsx     # Apply link with icon + hostname
  lib/
    api-client.ts         # apiFetch wrapper + ApiError
    query-client.ts       # makeQueryClient factory
    format.ts             # formatSalary, relativeTime
    countries.ts          # ISO2 country list with flags
    url.ts                # isSafeHttpUrl (http(s) allowlist for apply links)
    use-is-mobile.ts      # matchMedia hook for responsive sheet side
    utils.ts              # cn() Tailwind merge helper
public/
  portal-icons/           # Portal SVG icons (one per portal slug)
tests/
  unit/                   # Vitest + RTL unit tests
  e2e/                    # Playwright E2E (config ready; tests in future milestone)
```

## Configuration

Copy `.env-example` to `.env.local` and set:

```
API_BASE_URL=http://localhost:8088
```

`API_BASE_URL` is the single source of truth for the API URL, shared with the
backend via the root `.env`. `next.config.mjs` exposes it to the browser bundle
as `NEXT_PUBLIC_API_BASE_URL`, which is what `src/lib/api-client.ts` reads.

## Development

```bash
npm install
npm run dev        # Next.js dev server on :3000
npm test           # Vitest unit tests
npm run test:e2e   # Playwright E2E (requires running app + backend)
npm run build      # Production build
```

## Testing

```bash
npm test           # 63 unit tests (filter schema, validateFilters, portal icon, cluster row, pagination bar, portal link, url allowlist, cluster detail error states, advanced filters sheet, profile api client)
```
