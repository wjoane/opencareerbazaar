# AGENTS.md

This file defines implementation guidance for AI coding agents working on OpenCareerBazaar.

## Engineering principles

Act as a principal software engineer experienced in architecture, design patterns, and software development.

- Be explicit when uncertain. Never present speculation as fact.
- Ask for missing information instead of guessing. If needed, ask 1-2 key questions immediately.
- Always flag inconsistencies, ambiguities, and contradictions.
- Challenge instructions when you disagree or have doubts.
- Never dismiss problems as "pre-existing". Ask whether they should be fixed immediately.
- Follow the SOLID design principles.
- Extract genuinely repeated code into shared functions/utilities (DRY).
- Minimize cyclomatic and cognitive complexity (KISS).
- Do not add abstractions, options, or defensive code without demonstrated need (YAGNI).
- Keep code deterministic where possible.
- Do not sacrifice code or test quality to reduce implementation effort.
- When tests fail, identify and fix the root cause. Never weaken assertions just to pass.
- Prefer small, reviewable commits.
- Limit each change to one specific thing, touching as few files or systems as possible. Do not touch unrelated code in the same step.
- When behavior changes, update tests and documentation in the same change.
- Do not add dependencies without justification and relevant documentation updates.
- Never silently change public interfaces, database schema, prompt contracts, environment variables, or Docker configuration.

## Project conventions

- Backend code lives in `apps/api`.
- Frontend code lives in `apps/web`.
- Reusable domain packages live in `packages`.
- Long-form documentation lives in `docs`.
- Infrastructure configuration lives in `infra` and Compose files.
- Cross-service tests live in `tests`.
- Tests should be run in the local docker setup using `make test`.
- Linting should be run in the local docker setup using `make lint`, and formatting using `make format`.

## Python conventions

- Use Python 3.12 or later.
- Use FastAPI for HTTP APIs.
- Use Pydantic for request, response, and LLM output contracts.
- Use SQLAlchemy 2 style ORM and Alembic migrations.
- Use explicit service classes for business logic.
- Use dependency injection for database sessions, settings, and clients.
- Do not put business logic inside route handlers.
- Keep LLM prompts versioned in `packages/ai/src/opencareerbazaar_ai/prompts/library`.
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

## Logging conventions

- Use the shared facade `from opencareerbazaar_shared.logging import get_logger`. Never use stdlib `logging.getLogger`, and never call loguru directly, in backend code.
- Get a logger per unit of work: `log = get_logger(component, domain)`. `component` is the service (`ingestion`, `normalization`, `deduplication`, `enhancement`, `documents`, `matching`, `api`); `domain` is the portal id whenever a single portal is in scope — `ingestion`, `normalization`, and `deduplication` all log per portal — and `"general"` (the default) only when no one portal applies, e.g. cross-portal dispatch/reclaim ticks, the API lifespan, and the outbox drainer.
- In helpers that run for one portal but do not receive its id, use `get_logger(component)` without a domain. The code that knows the portal wraps the work in `portal_log_scope(portal_id)`; outside such a scope the lines go to `general`. A log line that names a portal must never land in `general`, except for `enhancement`, whose clusters can span portals.
- Six levels, lowest to highest severity: `trace`, `debug`, `info`, `warn`, `error`, `fatal` (note: `warn`/`fatal`, not `warning`/`critical`). Each is a method on the logger.
- Keep the message a short, static string. Put variable data in keyword context, not interpolated strings: `log.info("scan complete", jobs=42)`, not `log.info(f"scan complete: {n} jobs")`.
- Pass exceptions with `exc=`; never format a traceback into the message: `log.error("scrape failed", exc=err)`. Stack traces are written only when that component's configured level is `TRACE`.
- Do not pass correlation ids by hand. They flow through contextvars set by the FastAPI middleware and Celery signals. In standalone scripts or entrypoints, wrap the work in `correlation_context()`.
- Logs are plain-text files at `<LOG_DIR>/<component>/<domain>/<date>.log`. One line per event; multi-line only for stack traces. Not JSON.
- Configure levels via env: `LOG_LEVEL` (global) and `LOG_<COMPONENT>_LEVEL` per component (`LOG_INGESTION_LEVEL`, `LOG_NORMALIZATION_LEVEL`, `LOG_DEDUPLICATION_LEVEL`, `LOG_ENHANCEMENT_LEVEL`, `LOG_DOCUMENTS_LEVEL`, `LOG_MATCHING_LEVEL`, `LOG_API_LEVEL`); `LOG_DIR` sets the output root. Update `.env-example` when adding a component or variable.
- Never put secrets or sensitive personal data in a message or context. Key-name redaction masks known sensitive keys (including compound keys like `s3_secret_access_key`); exception message text is additionally scanned for `key=value` and bearer-token patterns. Both are backstops, not a license to log them. See Security conventions.
- Log timestamps use local wall-clock time for operator readability. This is the one place we deviate from the UTC rule; database timestamps stay UTC (see Database conventions).
- The engine (loguru) sits behind the `LogSink` interface; only `FileLogSink` exists today. Add new targets (terminal, remote, bucket) as a new `LogSink`, not by changing call sites.
- See `packages/shared/README.md`.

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

## Comment conventions

- Avoid inline comments; prefer concise class or method documentation.
- Prefer self-documenting names and code.
- Document non-obvious architectural decisions in code comments or documentation.

## Version control conventions

- Use a feature branch with an incremental number for new features (feature/M<#>-short-description)
- Use a bugfix branch with an incremental number for bug fixes (bugfix/M<#>-short-description)
- Use one branch per milestone and one commit per task. Work locally, and push only when something on GitHub needs it.
- Never put links to AI sessions, such as `Claude-Session:` lines, in commit messages or pull requests. A `Co-Authored-By:` line is fine.
- When the milestone is finished, push the branch and open one pull request. `main` does not change before that.
- Changes reach `main` only through a pull request with passing checks, as a squash merge. Keep the feature/ bugfix branches unchanged after the merge.
- Read the AI review of the pull request. Fix or answer every finding before the merge.
- A bot may commit formatting to the branch of a pull request. Pull before the next push.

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

## Code review conventions

Evaluate:

- Compliance with documented specifications and requirements.
- DRY, KISS, SOLID, and YAGNI: redundancy, complexity, coupling, naming, and consistency.
- Bugs, unhandled realistic edge cases, and silent failures. Prefer failing loudly over hiding bugs.
- Performance.
- Readability and maintainability.
- Security vulnerabilities.
- Test coverage.

Actively look for code or tests that should be removed or simplified:

- **Over-engineering:** abstractions, options, or indirection with one caller and no realistic second use.
- **Over-defensive code:** unnecessary `try`/`catch`, null/undefined guards, or fallbacks for states already excluded by types/callers. Identify which caller could produce the state. If none can, treat it as dead code.
- **Paranoid validation:** excessive validation, normalization, casting, or formatting of predictable inputs, especially configuration/admin inputs.
- **Small single-use functions:** inline helpers used once when their name adds no meaning beyond the implementation, especially predicates that only restate an operator.
- **Extreme edge cases:** remove code/tests for highly speculative, very low-value situations.
- **Tests preserving dead code:** if a test must bypass the type system to reach a branch, treat that as evidence the branch is unreachable and recommend deleting both.

Review output requirements:

- Start with a brief overall code-quality summary.
- Anchor every finding to `file_path:line` using the file's real line numbers. When reviewing a pasted excerpt instead of a file, number the excerpt from 1 as presented.
- Give clear improvement suggestions for every finding.
- If no issues exist, briefly state that the code follows best practices.

## Definition of done

A change is ready when:

- Tests pass locally or in Docker.
- Linting and formatting pass.
- Public interfaces are documented.
- Database migrations are included when needed.
- AI prompts have structured outputs and parser tests.
- Security-sensitive behavior has been reviewed.