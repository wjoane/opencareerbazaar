# Web app

Status: Partially implemented. The current `apps/web` app provides a functional job search UI backed by the cluster search API. Profile setup, match explanations, generated documents, and application tracking are planned.

## Implemented

- Home page: cluster feed with server-side prefetch (Next.js App Router RSC).
- Primary filter bar: keyword, remote policy, employment type, portal selector.
- Advanced filters sheet: skills include/exclude, exclude-unknown-field toggles.
- Sort controls: posted date (desc/asc), title (asc/desc).
- Pagination bar with cursor-based page navigation.
- Cluster detail: full overlay via Next.js parallel `@modal` slot and `(.)jobs/[id]` intercepting route; also accessible as a standalone page at `/jobs/[id]`.
- Portal icons alongside each cluster source link.
- TanStack Query for client-side filter/page transitions; Zod for URL search-param validation.

## Role

Provide the product interface for profile setup, job browsing, match explanations, generated documents, and application tracking.

## Architecture

```text
Input boundary
  -> validation
  -> domain service
  -> repository or external client
  -> result contract
  -> observability event
```

## How it works

User action -> API request -> async workflow status -> result display -> feedback collection.

## Recommended tech stack

Next.js, React, TypeScript, Tailwind, shadcn/ui, TanStack Query, TanStack Table, Zod.

## Implementation guidance

- Define clear Pydantic input and output schemas.
- Keep side effects behind injected clients or repositories.
- Add unit tests before connecting to workers or routes.
- Add integration tests for database, queue, vector DB, or object storage behavior when relevant.
- Log correlation IDs and workflow IDs.
- Update `.env-example` when new configuration is needed.

## First implementation tasks

1. Define domain schemas.
2. Implement one happy-path service method.
3. Add fake clients for tests.
4. Add repository methods or API client methods.
5. Wire the service into a route or worker task.
6. Document expected failure modes.

## Failure modes to handle

- Invalid input.
- External service timeout.
- Duplicate request.
- Partial workflow completion.
- Retry limit exceeded.
- Missing or stale data.

## Definition of done

- Unit tests cover the main behavior.
- Integration test exists if external storage is used.
- Public contracts are documented.
- Logs do not expose secrets or private resume content.
- Any AI output is validated before persistence.
