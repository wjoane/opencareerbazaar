# Security requirements

## Data classification

Resumes, generated application documents, and user preferences are sensitive personal data.

## Authentication and authorization

- Enable auth before public deployment.
- Use Keycloak or another OIDC provider.
- Apply row-level ownership checks in service logic.
- Do not expose administrative endpoints without explicit roles.

## File upload security

- Limit file size.
- Accept only known file types.
- Validate MIME type and extension.
- Scan or sandbox parsing if deployed publicly.
- Store original files in private object storage.
- Never log raw resume content.

## LLM security

- Never send secrets to model prompts.
- Strip hidden metadata from uploaded documents where possible.
- Use prompt templates with explicit output schemas.
- Store source evidence IDs for generated claims.
- Add unsupported-claim checks for resume and cover letter generation.

## Crawling security

- Respect robots.txt when enabled.
- Rate limit per domain.
- Use a clear user agent.
- Do not crawl authenticated sources unless permission and terms are explicit.

## Secrets

- Use `.env` for local development only.
- Use a secret manager in production.
- Rotate LiteLLM, database, object storage, and auth secrets.
- Never commit credentials.

## Audit logging

Log:

- User login and profile changes.
- Resume uploads and deletions.
- Generated document creation.
- Application status changes.
- Administrative configuration changes.

Do not log:

- Raw resumes.
- Raw generated documents.
- API keys.
- Auth tokens.
