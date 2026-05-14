# Operations

## Local development

Use Docker Compose:

```bash
make dev-up
```

Important local URLs:

| Service | URL |
|---|---|
| Web | `http://localhost:3000` |
| API | `http://localhost:8000` |
| Qdrant | `http://localhost:6333` |
| MinIO console | `http://localhost:9001` |
| LiteLLM | `http://localhost:4000` |
| Ollama | `http://localhost:11434` |
| MLflow | `http://localhost:5000` |

## Deployment model

The first deployment can run on a single VPS with Docker Compose. A later deployment should split:

- Web and API containers.
- Worker containers.
- Managed PostgreSQL.
- Persistent object storage.
- Dedicated GPU host for vLLM.
- Monitoring stack.

## Backups

Back up:

- PostgreSQL database.
- MinIO buckets.
- Qdrant storage.
- MLflow artifacts.
- DVC remote.

Recommended frequency:

- Daily database backups.
- Daily object storage sync.
- Weekly full restore test.

## Monitoring

Track:

- API latency and error rate.
- Worker queue length.
- Job ingestion success rate.
- LLM request latency and failure rate.
- Qdrant query latency.
- Model scoring latency.
- Disk usage for object storage and vector DB.

## Runbooks

Add runbooks for:

- Failed ingestion source.
- Broken LLM gateway.
- Qdrant unavailable.
- PostgreSQL migration failure.
- MinIO bucket permission issue.
- Model scoring drift.
