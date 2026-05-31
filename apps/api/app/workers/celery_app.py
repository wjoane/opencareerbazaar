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
    "app.workers.ingestion_tasks.run_portal_full_discovery": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.run_portal_incremental_discovery": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.dispatch_due_scrape_jobs": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.scrape_listing": {"queue": "scraping"},
    "app.workers.normalization_tasks.normalize_listing": {"queue": "normalization"},
    "app.workers.dedup_tasks.deduplicate_version": {"queue": "deduplication"},
}

# Celery beat schedules.
celery_app.conf.beat_schedule = {
    "ingestion-dispatch-due-portal-scans": {
        "task": "app.workers.ingestion_tasks.dispatch_due_portal_scans",
        "schedule": 60.0,
    },
    "ingestion-dispatch-due-scrape-jobs": {
        "task": "app.workers.ingestion_tasks.dispatch_due_scrape_jobs",
        "schedule": settings.scrape_dispatch_interval_seconds,
    },
}
