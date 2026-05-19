# Web application

Status: Planned.

The current web application is a placeholder Next.js app. The sections below describe the intended product UI, not screens that exist today.

## Responsibilities

- Resume upload and profile review.
- Job browser with filters and match explanations.
- Job detail pages with evidence and skill gaps.
- Application assistant workflow.
- Application pipeline tracker.
- User feedback collection for ranking improvement.

## Intended stack

- Next.js App Router
- React
- TypeScript
- Tailwind CSS
- shadcn/ui
- TanStack Query
- TanStack Table
- Zod for frontend validation
- Playwright for browser tests once product screens exist

## Architecture

```text
app routes -> feature components -> API client -> FastAPI backend
                       -> reusable UI components
```

Keep feature modules separated by product area:

- `features/jobs`
- `features/profile`
- `features/applications`
- `features/documents`
- `features/settings`

## Testing

Run from the repository root:

```bash
make test-web
```

`npm test` currently prints a placeholder reminder; there is no real frontend unit or browser test suite yet.
