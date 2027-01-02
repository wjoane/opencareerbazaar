"""Tests for the in-memory fixed-window login rate limiter (M25)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.core.rate_limit import InMemoryFixedWindowLimiter


class _Clock:
    """Injectable clock so window rollover can be tested deterministically."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def _make_limiter(
    max_attempts: int = 3, window_seconds: int = 60
) -> tuple[InMemoryFixedWindowLimiter, _Clock]:
    clock = _Clock(datetime(2026, 1, 1, tzinfo=timezone.utc))
    limiter = InMemoryFixedWindowLimiter(
        max_attempts=max_attempts, window_seconds=window_seconds, now_fn=clock
    )
    return limiter, clock


def test_allows_attempts_under_the_limit() -> None:
    """Each attempt up to max_attempts within the window is allowed."""
    limiter, _ = _make_limiter(max_attempts=3)

    assert limiter.allow("1.2.3.4", "a@example.com") is True
    assert limiter.allow("1.2.3.4", "a@example.com") is True
    assert limiter.allow("1.2.3.4", "a@example.com") is True


def test_blocks_after_max_attempts_within_window() -> None:
    """The (client_ip, email) pair is blocked once max_attempts is reached."""
    limiter, _ = _make_limiter(max_attempts=3)

    for _ in range(3):
        assert limiter.allow("1.2.3.4", "a@example.com") is True

    assert limiter.allow("1.2.3.4", "a@example.com") is False


def test_window_resets_after_window_seconds() -> None:
    """A new window starts once window_seconds has elapsed."""
    limiter, clock = _make_limiter(max_attempts=1, window_seconds=60)

    assert limiter.allow("1.2.3.4", "a@example.com") is True
    assert limiter.allow("1.2.3.4", "a@example.com") is False

    clock.advance(61)

    assert limiter.allow("1.2.3.4", "a@example.com") is True


def test_different_keys_are_tracked_independently() -> None:
    """Distinct (client_ip, email) pairs do not share a counter."""
    limiter, _ = _make_limiter(max_attempts=1)

    assert limiter.allow("1.2.3.4", "a@example.com") is True
    assert limiter.allow("1.2.3.4", "b@example.com") is True
    assert limiter.allow("5.6.7.8", "a@example.com") is True


def test_reset_clears_the_counter() -> None:
    """reset() lets a (client_ip, email) pair attempt again immediately."""
    limiter, _ = _make_limiter(max_attempts=1)

    assert limiter.allow("1.2.3.4", "a@example.com") is True
    assert limiter.allow("1.2.3.4", "a@example.com") is False

    limiter.reset("1.2.3.4", "a@example.com")

    assert limiter.allow("1.2.3.4", "a@example.com") is True


def test_reset_on_unknown_key_is_a_no_op() -> None:
    """reset() on a key with no counter does not raise."""
    limiter, _ = _make_limiter()
    limiter.reset("9.9.9.9", "never-attempted@example.com")


def test_expired_counters_are_evicted() -> None:
    """Counters whose window has elapsed are dropped, not kept forever."""
    limiter, clock = _make_limiter(max_attempts=1, window_seconds=60)

    limiter.allow("1.2.3.4", "a@example.com")
    assert ("1.2.3.4", "a@example.com") in limiter._counters

    clock.advance(61)
    limiter.allow("5.6.7.8", "b@example.com")

    assert ("1.2.3.4", "a@example.com") not in limiter._counters
