from celery import Celery

from app.core.config import settings

# ``celery_broker_url`` / ``celery_result_backend`` override ``redis_url``
# when set, so production can pin a dedicated DB index. Falls back to the
# bare Redis URL for local dev.
broker_url = settings.celery_broker_url or settings.redis_url
result_backend = settings.celery_result_backend or settings.redis_url

celery_app = Celery(
    "jobfitengine",
    broker=broker_url,
    backend=result_backend,
    include=[
        "app.workers.tasks",
        "app.workers.ingestion_tasks",
        "app.workers.normalization_tasks",
        "app.workers.dedup_tasks",
    ],
)

celery_app.conf.task_routes = {
    "app.workers.tasks.ingest_source": {"queue": "ingestion"},
    "app.workers.tasks.score_jobs": {"queue": "matching"},
    "app.workers.ingestion_tasks.dispatch_due_portal_scans": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.run_portal_full_scan": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.run_portal_incremental_scan": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.rescrape_listing": {"queue": "ingestion"},
    "app.workers.normalization_tasks.normalize_listing": {"queue": "normalization"},
    "app.workers.dedup_tasks.deduplicate_version": {"queue": "deduplication"},
}

# Celery beat: run the dispatcher every minute. The dispatcher itself
# is idempotent — it consults persistent run state to decide what to
# enqueue, so multiple beat instances or duplicate ticks are safe.
celery_app.conf.beat_schedule = {
    "ingestion-dispatch-due-portal-scans": {
        "task": "app.workers.ingestion_tasks.dispatch_due_portal_scans",
        "schedule": 60.0,
    },
}
