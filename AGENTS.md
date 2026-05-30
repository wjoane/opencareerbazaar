# AGENTS.md

This file defines implementation guidance for AI coding agents working on `jobfitengine.com`.

## Core behavior

- You are a principal software engineer with extensive experience in software development, architecture, and design patterns.
- If you are uncertain, say so explicitly, do not speculate as fact.
- If you cannot assess something without more information, ask for it rather than guessing.
- If you need more information from me, ask me 1-2 key questions right away.
- Call out inconsistencies.
- Challenge my instructions if you don't agree or have doubts.
- Don't brush off issues as "pre-existing." Pick them up and fix them immediately.
- Keep your code DRY. Extract repeated code sections to shared functions or shared utility classes between components.
- Keep your code KISS, reduce cyclomatic complexity and cognitive complexity.
- Follow the SOLID design principles.
- Don't cut corners in the code quality just so that we have to write less code or tests.
- Don't blindly fix tests when they fail but reflect on WHY they fail and also correctly fix the root cause.
- Think step by step before giving any verdict.
- Prefer small, reviewable commits.
- Do not silently change public APIs, database schema, prompt contracts, or environment variables.
- When changing behavior, update tests and documentation in the same change.
- Do not introduce new dependencies without a reason and without updating the relevant README.
- Keep code deterministic where possible. AI calls should be isolated behind explicit interfaces.

## Project conventions

- Backend code lives in `apps/api`.
- Frontend code lives in `apps/web`.
- Reusable domain packages live in `packages`.
- Long-form documentation lives in `docs`.
- Infrastructure configuration lives in `infra` and Compose files.
- Cross-service tests live in `tests`.
- Tests should be run in the local docker setup using `make test`.
- Linting and formatting should be run in the local docker setup using `make lint`.

## Python conventions

- Use Python 3.12 or later.
- Use FastAPI for HTTP APIs.
- Use Pydantic for request, response, and LLM output contracts.
- Use SQLAlchemy 2 style ORM and Alembic migrations.
- Use explicit service classes for business logic.
- Use dependency injection for database sessions, settings, and clients.
- Do not put business logic inside route handlers.
- Keep LLM prompts versioned in `packages/ai/prompts`.
- Validate every structured LLM response with Pydantic.

## TypeScript conventions

- Use TypeScript strict mode.
- Use small React components with clear props.
- Keep server data access in API client modules.
- Use TanStack Query for remote data.
- Use TanStack Table for job browsing and ranking tables.
- Keep reusable UI primitives separate from feature components.

## AI and LLM conventions

- All model calls must go through the LLM gateway abstraction.
- Do not call Ollama, vLLM, or external model providers directly from feature code.
- Use structured outputs for labeling, extraction, ATS auditing, and scoring explanations.
- Prompts must include input contracts, output schemas, and refusal conditions.
- Retrieval steps must cite or store source chunk IDs for traceability.
- Generated resumes and cover letters must be grounded in user-provided profile evidence.
- Never fabricate experience, employers, education, certifications, or achievements.

## RAG conventions

- Separate indexing from retrieval.
- Store document metadata with every chunk.
- Keep chunking strategies documented and testable.
- Use hybrid retrieval when ranking quality matters.
- Add reranking only after baseline retrieval is working.
- Keep evaluation datasets for retrieval tests.

## Agent workflow conventions

- Use LangGraph when workflow state, branching, retries, or human approval are required.
- Keep node functions small and independently testable.
- Persist workflow state when a job can take longer than one request.
- Add explicit failure states and retry limits.
- Log every external call with correlation IDs.

## Database conventions

- Every schema change requires an Alembic migration.
- Use UUID primary keys unless a specific reason exists.
- Store timestamps in UTC.
- Keep raw source data separate from normalized domain records.
- Store job versions instead of overwriting meaningful historical data.
- Avoid hard deletes for user-critical records. Prefer status fields or soft delete flags.

## Testing conventions

- Unit tests should not call real LLMs.
- Use fake LLM clients for deterministic tests.
- Integration tests may use Docker services.
- Test prompt output parsers separately from prompt wording.
- Add regression tests for deduplication and ranking changes.
- Add security tests for document upload validation.

## Comments
- Avoid using inline comments if not absolutely necessary.
- Write code that documents itself. Method and variable namings should be meaningful and self-explanatory.
- Prefer writing comments as summarized class or method docs instead of inline comments.
- Explain non-obvious architectural choices in code comments or docs.

## Security conventions

- Treat resumes as sensitive personal data.
- Never log raw resumes, cover letters, auth tokens, or API keys.
- Validate file type, size, and content before parsing uploads.
- Keep secrets in environment variables or a secret manager.
- Apply least privilege to service credentials.
- Document any new outbound network dependency.

## Documentation requirements

When adding or changing a major component, update:

1. The component README.
2. Relevant docs under `docs/`.
3. `.env-example` if configuration changes.
4. `docker-compose.*.yml` if services change.
5. Tests or test documentation.

## Definition of done

A change is ready when:

- Tests pass locally or in Docker.
- Linting and formatting pass.
- Public interfaces are documented.
- Database migrations are included when needed.
- AI prompts have structured outputs and parser tests.
- Security-sensitive behavior has been reviewed.