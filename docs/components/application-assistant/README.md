# Application assistant

Status: Planned.

## Role

The application assistant generates grounded application material for a selected job. It helps produce ATS-friendly resume variants, cover letters, keyword checks, and preparation notes.

## Architecture

```text
Application request
  -> retrieve job requirements
  -> retrieve profile evidence
  -> generate resume draft
  -> unsupported-claim audit
  -> ATS keyword audit
  -> cover letter generation
  -> user review
  -> document export
```

## Recommended stack

- LangGraph for workflow state and retries.
- LangChain for model calls and prompt templates.
- Pydantic for structured outputs.
- python-docx for DOCX generation.
- Playwright or WeasyPrint for PDF generation.
- MinIO for generated document storage.
- PostgreSQL for application and document metadata.

## Guardrails

- Do not invent experience.
- Every resume bullet must map to resume or profile evidence.
- Flag missing evidence before saving the generated document.
- Keep original and generated documents separate.
- Require user approval before treating generated documents as final.

## First implementation tasks

1. Define `ApplicationPackageRequest` and `GeneratedDocument` schemas.
2. Implement evidence retrieval for one job and one profile.
3. Generate a text-only resume summary.
4. Add unsupported-claim audit.
5. Persist generated text.
6. Add DOCX export later.
