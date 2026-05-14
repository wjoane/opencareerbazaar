from celery import Celery

from app.core.config import settings

celery_app = Celery(
    "jobfitengine",
    broker=settings.redis_url,
    backend=settings.redis_url,
)

celery_app.conf.task_routes = {
    "app.workers.tasks.ingest_source": {"queue": "ingestion"},
    "app.workers.tasks.score_jobs": {"queue": "matching"},
}
