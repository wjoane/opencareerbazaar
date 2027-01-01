from app.workers.celery_app import on_task_postrun, on_task_prerun
from opencareerbazaar_shared.logging import get_correlation_id


def test_prerun_sets_short_correlation_id():
    on_task_prerun(task_id="abcdef0123456789")
    assert get_correlation_id() == "abcdef01"
    on_task_postrun()
    assert get_correlation_id() is None
