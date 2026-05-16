# Project skeleton

```text
jobfitengine/
  AGENTS.md
  CLAUDE.md
  README.md
  .env-example
  docker-compose.yml
  docker-compose.dev.yml
  docker-compose.prod.yml
  Makefile

  apps/
    api/
      app/
        core/
        routers/
        workers/
        scripts/
      tests/
      Dockerfile
      pyproject.toml
      README.md

    web/
      src/
        app/
      Dockerfile
      package.json
      README.md

  packages/
    ai/
      agents/
      evaluators/
      llm_gateway/
      prompts/
      rag/
      README.md
    ingestion/
      pyproject.toml
      README.md
      src/jobfitengine_ingestion/
        config.py
        contracts.py
        urls.py
        hashing.py
        mapping.py
        http.py
        pipeline.py
        discovery/
        scrapers/
        storage/
      tests/
    matching/
      features/
      inference/
      training/
      README.md
    documents/
      cover_letter_generator/
      resume_generator/
      resume_parser/
      README.md
    shared/
      README.md

  docs/
    components/
    *.md
    *.mmd

  infra/
    litellm/
    README.md

  scripts/
    init_local.sh

  tests/
    integration/
```

## Ownership model

| Area | Primary owner |
|---|---|
| `apps/api` | Backend engineer |
| `apps/web` | Frontend engineer |
| `packages/ai` | AI engineer |
| `packages/ingestion` | Data/backend engineer |
| `packages/matching` | ML engineer |
| `packages/documents` | AI/product engineer |
| `infra` | Platform engineer |
| `docs` | Shared ownership |
