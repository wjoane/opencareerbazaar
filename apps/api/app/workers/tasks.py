from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.tasks.ingest_source")
def ingest_source(source_id: str) -> dict[str, str]:
    return {"source_id": source_id, "status": "queued"}


@celery_app.task(name="app.workers.tasks.score_jobs")
def score_jobs(user_id: str) -> dict[str, str]:
    return {"user_id": user_id, "status": "queued"}
