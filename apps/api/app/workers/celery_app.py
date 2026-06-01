from celery import Celery
from celery.signals import task_postrun, task_prerun, worker_process_init

from app.core.config import settings
from app.core.logging_setup import setup_logging
from jobfitengine_shared.logging import clear_correlation_id, set_correlation_id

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


@worker_process_init.connect  # type: ignore[untyped-decorator]
def _configure_worker_logging(**_kwargs: object) -> None:
    setup_logging()


@task_prerun.connect  # type: ignore[untyped-decorator]
def on_task_prerun(task_id: str | None = None, **_kwargs: object) -> None:
    set_correlation_id(task_id[:8] if task_id else None)


@task_postrun.connect  # type: ignore[untyped-decorator]
def on_task_postrun(**_kwargs: object) -> None:
    clear_correlation_id()
