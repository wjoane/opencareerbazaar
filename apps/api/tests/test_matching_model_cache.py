"""PredictorCache: bounded per-process LRU of loaded match predictors (M29-T5)."""

from __future__ import annotations

import uuid

import pytest

from app.services.matching.model_cache import PredictorCache


class _CountingLoader:
    """A fake pipeline loader that records every load it serves."""

    def __init__(self) -> None:
        self.loads: list[str] = []

    def __call__(self, model_uri: str):
        self.loads.append(model_uri)
        return object()


def _ids(count: int) -> list[uuid.UUID]:
    return [uuid.uuid4() for _ in range(count)]


def test_hit_serves_the_cached_predictor_without_reloading():
    loader = _CountingLoader()
    cache = PredictorCache(2, loader=loader)
    model_id = uuid.uuid4()

    first = cache.get(model_id, "runs:/a/model/pipeline.pkl")
    second = cache.get(model_id, "runs:/a/model/pipeline.pkl")

    assert first is second
    assert loader.loads == ["runs:/a/model/pipeline.pkl"]


def test_size_stays_bounded_and_oldest_entry_is_evicted():
    loader = _CountingLoader()
    cache = PredictorCache(2, loader=loader)
    first, second, third = _ids(3)

    cache.get(first, "uri-1")
    cache.get(second, "uri-2")
    cache.get(third, "uri-3")

    assert len(cache) == 2
    assert first not in cache
    assert second in cache and third in cache


def test_recent_access_protects_an_entry_from_eviction():
    loader = _CountingLoader()
    cache = PredictorCache(2, loader=loader)
    first, second, third = _ids(3)

    cache.get(first, "uri-1")
    cache.get(second, "uri-2")
    cache.get(first, "uri-1")
    cache.get(third, "uri-3")

    assert first in cache and third in cache
    assert second not in cache


def test_evicted_entry_is_reloaded_on_next_access():
    loader = _CountingLoader()
    cache = PredictorCache(1, loader=loader)
    first, second = _ids(2)

    cache.get(first, "uri-1")
    cache.get(second, "uri-2")
    cache.get(first, "uri-1")

    assert loader.loads == ["uri-1", "uri-2", "uri-1"]


def test_non_positive_size_is_rejected():
    with pytest.raises(ValueError):
        PredictorCache(0)
