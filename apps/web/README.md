# Web application

Status: MVP shipped (M6); profile page added (M23).

## What's built

- `/` landing page: public marketing placeholder (hero + sign-up CTA). The only
  page reachable without a session besides the static content pages and `/auth/*`.
- `/jobs` page: cluster feed with a primary filter bar (employment type, remote policy, country, seniority + sort). Below `sm` the bar collapses to a single **Filters [N]** button + sort. Active filters render as removable chips beside the result count, with a **Clear all** control.
- Advanced filters sheet: a complete filter surface — repeats the four primary filters and adds contract term, country, visa, salary, education, and skills (must-have / must-not-have), each with an exclude-unknown checkbox. Right-side sheet on desktop, bottom sheet on mobile. Buffered edits are validated (salary min ≤ max, no skill in both lists) and Apply is blocked with inline errors until valid; only Apply writes to the URL.
- Cluster detail: full job description, sources list with portal icons, compensation, location, requirements, skills, languages. Apply links are restricted to `http(s)`; a 404 shows a not-found state while transient/network errors show a retry.
- Intercepted modal route: clicking a row opens a fullscreen overlay; opening in a new tab renders the standalone page
- `/profile` page (`src/app/profile/`, `src/features/profile/`): upload a
  PDF/DOCX resume, poll while the backend extracts a structured profile
  (`extracting` status auto-refetches every 2s), review/edit the extracted
  data, save manual edits, and retry extraction after a failure. Upload errors
  are worded from the status (`upload-error.ts`): only a 422 blames the file,
  a 503 reports a temporary outage, and the profile list is refetched even on
  failure so a resume that was stored but not queued stays actionable. Since M26:
  **finalize** a `ready` profile (confirmation dialog with immutability +
  external-LLM egress disclosure), **duplicate** to iterate, a read-only editor
  once finalized, and a per-profile **match-filter** editor
  (`src/features/matching/`, incl. the language filter). Talks to
  `POST /api/v1/resumes` and the `/api/v1/profiles` routes (incl.
  `finalize`/`duplicate`/`match-filter`).
- `/matches` page (`src/app/matches/`, `src/features/matching/`, M28):
  scored job recommendations for a finalized profile. A profile selector
  (finalized profiles only) and the selected profile plus an optional threshold
  override live in the URL (`?profile=<id>&threshold=<n>`); the threshold defaults
  from the API list response (`MATCHING_DISPLAY_THRESHOLD`, 0.60). Matches render
  in above-/below-threshold sections split by a divider, each row showing a
  2-decimal score badge, a source badge (LLM / Model / Feedback), an expandable
  six-subscore breakdown with rationale, and 👍 / 👎 / dismiss controls with
  optimistic updates and rollback (dismiss removes the row from the default view).
  A stats banner reports "N scored in total · M pending" from `/matches/stats`, and an
  egress-disclosure note repeats that a redacted profile is sent to external LLM
  providers. Talks to the `/api/v1/profiles/{id}/matches`,
  `.../matches/stats`, and `.../matches/{cluster_id}/feedback` routes; cluster
  detail opens through the existing `@modal` overlay. A **Matches** nav link (and
  the **Profile** link) appear only for logged-in users.
- `/admin` pipeline dashboard (`src/app/admin/`, `src/features/admin/`,
  M24): read-only monitoring of the discovery → scraping → normalization →
  deduplication → enhancement pipeline. Per-stage status donuts (discovery
  shows both listing lifecycle and run health), optional portal → run
  drilldown, a runs table with page counts, and a new-listings-per-page
  chart. Gated by admin role (M25: role-based session auth); unauthenticated
  users see a login screen. Data auto-refreshes every 10 s. Not linked from
  the public nav.
- Stub pages: About, How it works, FAQ, Contact, Privacy, Terms, Cookies, For employers, Reset password (needs email delivery)
- `/auth/sign-in` and `/auth/sign-up`: working forms (`src/features/auth/`)
- Auth routing: `src/middleware.ts` gates `/jobs`, `/profile`, `/matches`,
  `/account` (change password), and `/admin`, redirecting to `/auth/sign-in?next=<path>`; everything else (`/`,
  the stub pages, `/auth/*`) is public. Sign-in and sign-up land on `next`, or
  `/jobs` by default; sign-out lands on `/`. In the browser a 401 from a feature
  call also redirects to sign-in — `me()` opts out of that (`redirectOn401:
  false`), because its 401 is how the app learns nobody is signed in and
  redirecting would eject anonymous visitors from public pages.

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
    jobs/                 # Cluster feed (RSC with prefetch)
    jobs/[id]/            # Standalone cluster detail page
    profile/              # Resume upload + profile review/edit page (M23)
    matches/              # Scored matches for a finalized profile (M28)
    about/ faq/ ...       # Stub content pages
    page.tsx              # Public landing page (placeholder)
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
  features/matching/        # Match filter editor (M26) + /matches page (M28)
    api.ts                # Typed API client (matches list/stats/feedback)
    hooks.ts              # TanStack Query hooks incl. optimistic feedback
    components/
      matches-view.tsx    # Page body: profile select, stats, threshold override
      match-list.tsx      # Above/below-threshold partition + divider
      match-row.tsx       # Scored row (adapts jobs/cluster-row.tsx)
      score-badge.tsx     # 2-decimal score
      score-breakdown.tsx # Six subscore bars + rationale ("n/a" for nulls)
      source-badge.tsx    # LLM / Model / Feedback provenance
      feedback-controls.tsx # 👍 / 👎 / dismiss with optimistic update + rollback
      profile-select.tsx  # Finalized-profile picker
      match-filter-editor.tsx # Per-profile match filter (M26)
  features/jobs/
    api.ts                # Typed API client + all response types
    filter-schema.ts      # URL ↔ FilterState codec, toApiRequest, validateFilters
    filter-options.ts     # Shared enum option lists (DRY across bar + sheet)
    components/
      cluster-list.tsx    # Client component: query, filters, pagination
      cluster-row.tsx     # Jobs feed row with portal icon stack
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
