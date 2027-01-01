from celery import Celery
from celery.signals import task_postrun, task_prerun, worker_process_init

from app.core.config import settings
from app.core.logging_setup import setup_logging
from opencareerbazaar_shared.logging import clear_correlation_id, set_correlation_id

broker_url = settings.celery_broker_url
result_backend = settings.celery_result_backend

# Configure logging immediately at module import time to ensure it's set up
# before any task imports or signal handlers fire. This prevents ensure_configured()
# from being called with the default INFO level if any code logs before the
# worker_process_init signal fires.
setup_logging()

celery_app = Celery(
    "opencareerbazaar",
    broker=broker_url,
    backend=result_backend,
    include=[
        "app.workers.ingestion_tasks",
        "app.workers.normalization_tasks",
        "app.workers.enhancement_tasks",
        "app.workers.dedup_tasks",
        "app.workers.outbox_tasks",
        "app.workers.documents_tasks",
        "app.workers.matching_tasks",
    ],
)

celery_app.conf.task_routes = {
    "app.workers.ingestion_tasks.dispatch_due_full_scans": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.dispatch_due_incremental_scans": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.run_portal_full_discovery": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.run_portal_incremental_discovery": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.dispatch_due_scrape_jobs": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.dispatch_next_scrape_job": {"queue": "ingestion"},
    "app.workers.ingestion_tasks.scrape_listing": {"queue": "scraping"},
    "app.workers.normalization_tasks.normalize_listing": {"queue": "normalization"},
    "app.workers.enhancement_tasks.enhance_cluster": {"queue": "enhancement"},
    "app.workers.dedup_tasks.deduplicate_version": {"queue": "deduplication"},
    "app.workers.documents_tasks.extract_profile": {"queue": "documents"},
    "app.workers.matching_tasks.score_match": {"queue": "matching"},
    "app.workers.matching_tasks.dispatch_match_scoring": {"queue": "matching"},
    "app.workers.matching_tasks.matching_maintenance": {"queue": "matching"},
    "app.workers.matching_tasks.train_match_model": {"queue": "matching"},
    "app.workers.matching_tasks.rescore_match_llm": {"queue": "matching"},
    # Cross-cutting maintenance dispatcher; rides the beat-driven ingestion queue.
    "app.workers.outbox_tasks.drain_stalled_outboxes": {"queue": "ingestion"},
}

# Beat counts an interval from its own start, so ticking full scans only once per
# full interval would leave a new installation without jobs for a whole day (and
# without incremental scans, which need a completed full run). Tick at the shorter
# interval instead; the scheduler service decides which portals are due.
full_scan_check_minutes = min(
    settings.discovery_full_interval_minutes,
    settings.discovery_incremental_interval_minutes,
)

# Celery beat schedules.
celery_app.conf.beat_schedule = {
    "ingestion-dispatch-due-full-scans": {
        "task": "app.workers.ingestion_tasks.dispatch_due_full_scans",
        "schedule": full_scan_check_minutes * 60,
    },
    "ingestion-dispatch-due-incremental-scans": {
        "task": "app.workers.ingestion_tasks.dispatch_due_incremental_scans",
        "schedule": settings.discovery_incremental_interval_minutes * 60,
    },
    "ingestion-dispatch-due-scrape-jobs": {
        "task": "app.workers.ingestion_tasks.dispatch_due_scrape_jobs",
        "schedule": settings.scrape_dispatch_interval_seconds,
    },
    "drain-stalled-outboxes": {
        "task": "app.workers.outbox_tasks.drain_stalled_outboxes",
        "schedule": settings.outbox_drain_interval_seconds,
    },
    "matching-dispatch-new-clusters": {
        "task": "app.workers.matching_tasks.dispatch_match_scoring",
        "schedule": settings.matching_dispatch_interval_seconds,
    },
    "matching-maintenance": {
        "task": "app.workers.matching_tasks.matching_maintenance",
        "schedule": settings.matching_maintenance_interval_seconds,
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
