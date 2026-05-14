# Web application

The web application is the user interface for `jobfitengine.com`.

## Responsibilities

- Resume upload and profile review.
- Job browser with filters and match explanations.
- Job detail pages with evidence and skill gaps.
- Application assistant workflow.
- Application pipeline tracker.
- User feedback collection for ranking improvement.

## Recommended stack

- Next.js App Router
- React
- TypeScript
- Tailwind CSS
- shadcn/ui
- TanStack Query
- TanStack Table
- Zod for frontend validation
- Playwright for browser tests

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
