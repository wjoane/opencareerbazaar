"""Regression guard for Celery queue/consumer wiring.

Every queue a task is routed to (``celery_app.conf.task_routes``) must be consumed
by a worker. A Celery worker started without ``--queues`` only consumes the default
``celery`` queue, so a task routed to a named queue with no matching ``--queues``
consumer is silently dropped on the floor and the pipeline stalls.

``CONSUMED_QUEUES`` mirrors the ``--queues`` flags declared across the worker services
in ``docker-compose.yml`` (``worker`` and ``scraper-worker``). Keep the two in sync:
this test fails if a routed queue has no consumer, or a consumer references a queue
no task is routed to.
"""

from app.workers.celery_app import celery_app

CONSUMED_QUEUES = {
    # docker-compose.yml `worker` service --queues
    "ingestion",
    "normalization",
    "enhancement",
    "deduplication",
    "documents",
    "matching",
    # docker-compose.yml `scraper-worker` service --queues
    "scraping",
}


def _routed_queues() -> set[str]:
    return {route["queue"] for route in celery_app.conf.task_routes.values()}


def test_every_routed_queue_has_a_consumer() -> None:
    unconsumed = _routed_queues() - CONSUMED_QUEUES
    assert not unconsumed, (
        f"Tasks are routed to queues no worker consumes: {sorted(unconsumed)}. "
        "Add them to a worker's --queues in docker-compose.yml."
    )


def test_no_consumer_queue_is_orphaned() -> None:
    orphaned = CONSUMED_QUEUES - _routed_queues()
    assert not orphaned, (
        f"Workers declare --queues no task is routed to: {sorted(orphaned)}. "
        "Remove the stale queue or add a task route."
    )


def test_matching_maintenance_routed_to_matching_queue() -> None:
    routes = celery_app.conf.task_routes
    task = "app.workers.matching_tasks.matching_maintenance"
    assert routes[task]["queue"] == "matching"


def test_rescore_match_llm_routed_to_matching_queue() -> None:
    routes = celery_app.conf.task_routes
    task = "app.workers.matching_tasks.rescore_match_llm"
    assert routes[task]["queue"] == "matching"


def test_full_scans_are_checked_more_often_than_they_are_due() -> None:
    """A new installation must not wait a whole full interval for its first scan."""
    from app.core.config import settings

    entry = celery_app.conf.beat_schedule["ingestion-dispatch-due-full-scans"]
    assert entry["schedule"] == settings.discovery_incremental_interval_minutes * 60
    assert entry["schedule"] < settings.discovery_full_interval_minutes * 60


def test_matching_maintenance_beat_entry_scheduled() -> None:
    from app.core.config import settings

    entry = celery_app.conf.beat_schedule["matching-maintenance"]
    assert entry["task"] == "app.workers.matching_tasks.matching_maintenance"
    assert entry["schedule"] == settings.matching_maintenance_interval_seconds
