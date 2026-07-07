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
| MinIO console | `http://localhost:9001` |
| LiteLLM | `http://localhost:4000` |
| Ollama | `http://localhost:11434` |

### Optional services (`future` profile)

Qdrant and MLflow are provisioned for planned work (RAG retrieval and experiment
tracking, respectively) but are not yet consumed by any service, so they are gated
behind the Compose `future` profile and do **not** start with `make dev-up`. Enable
them explicitly when working on those features:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml --profile future up -d
```

| Service | URL (when enabled) |
|---|---|
| Qdrant | `http://localhost:6333` |
| MLflow | `http://localhost:5000` |

## Workers and queues

`make dev-up` starts the full stack, including the Celery services that drive the
ingestion → normalization → enhancement → deduplication pipeline continuously:

- `scheduler` — Celery beat; dispatches due portal scans (every 60s) and scrape
  jobs (every `scrape_dispatch_interval_seconds`), and redrives stalled outboxes.
- `scraper-worker` — consumes the `scraping` queue (`scrape_listing`).
- `worker` — consumes the remaining pipeline queues.

Each task is routed to a named queue, and a worker only consumes the queues named in
its `--queues` flag, so every routed queue must have a consumer:

| Queue | Consumed by | Tasks |
|---|---|---|
| `ingestion` | `worker` | portal-scan dispatch, discovery, scrape dispatch, outbox drain |
| `scraping` | `scraper-worker` | `scrape_listing` |
| `normalization` | `worker` | `normalize_listing` |
| `enhancement` | `worker` | `enhance_cluster` (post-dedup LLM gap-fill via LiteLLM, M21) |
| `deduplication` | `worker` | `deduplicate_version` |
| `documents` | `worker` | `extract_profile` (resume → structured profile via LiteLLM, M23; independent of the job pipeline) |

The handoff between stages uses the `normalizer_jobs → dedup_jobs → enhancer_jobs`
outbox tables; the beat-scheduled `drain_stalled_outboxes` re-enqueues any row whose
publish failed, so a transient broker or downstream outage self-heals on the next tick.
`apps/api/tests/test_celery_queue_topology.py` guards that every routed queue has a
consumer.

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
