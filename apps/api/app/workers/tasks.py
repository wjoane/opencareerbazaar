from app.workers.celery_app import celery_app


@celery_app.task(name="app.workers.tasks.ingest_source")  # type: ignore[untyped-decorator]
def ingest_source(source_id: str) -> dict[str, str]:
    return {"source_id": source_id, "status": "queued"}


@celery_app.task(name="app.workers.tasks.score_jobs")  # type: ignore[untyped-decorator]
def score_jobs(user_id: str) -> dict[str, str]:
    return {"user_id": user_id, "status": "queued"}
