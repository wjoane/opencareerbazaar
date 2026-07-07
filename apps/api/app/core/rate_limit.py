"""Login rate limiting using an in-memory fixed-window counter.

Counts every register/login attempt (not just failures) by (client IP,
email) and blocks after the configured limit is reached within a window.
The window resets after the window duration. Per-process state is
acceptable for a prototype; a Redis implementation can replace this
without touching the API code.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable, Protocol


class LoginRateLimiter(Protocol):
    """Interface for login rate limiting."""

    def allow(self, client_ip: str, email: str) -> bool:
        """Check if a login attempt is allowed.

        Args:
            client_ip: Client IP address.
            email: Email being logged in.

        Returns:
            True if the attempt is allowed, False if rate-limited.
        """
        ...

    def reset(self, client_ip: str, email: str) -> None:
        """Reset the counter for a (client_ip, email) pair after successful auth.

        Args:
            client_ip: Client IP address.
            email: Email being logged in.
        """
        ...


class InMemoryFixedWindowLimiter:
    """In-memory fixed-window rate limiter.

    Tracks failed attempts per (client_ip, email) within a window.
    After the window expires, the counter resets. The clock is injectable
    for testing.
    """

    def __init__(
        self,
        max_attempts: int = 10,
        window_seconds: int = 60,
        now_fn: Callable[[], datetime] | None = None,
    ):
        """Initialize the limiter.

        Args:
            max_attempts: Maximum attempts allowed per window.
            window_seconds: Window duration in seconds.
            now_fn: Clock function (defaults to timezone-aware UTC now).
        """
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self.now_fn = now_fn or (lambda: datetime.now(tz=timezone.utc))
        self._counters: dict[tuple[str, str], tuple[int, datetime]] = {}

    def allow(self, client_ip: str, email: str) -> bool:
        """Check if a login attempt is allowed.

        Args:
            client_ip: Client IP address.
            email: Email being logged in.

        Returns:
            True if allowed, False if rate-limited.
        """
        key = (client_ip, email)
        now = self.now_fn()

        self._evict_expired(now)

        if key not in self._counters:
            self._counters[key] = (1, now)
            return True

        count, window_start = self._counters[key]
        elapsed = (now - window_start).total_seconds()

        if elapsed > self.window_seconds:
            self._counters[key] = (1, now)
            return True

        if count < self.max_attempts:
            self._counters[key] = (count + 1, window_start)
            return True

        return False

    def _evict_expired(self, now: datetime) -> None:
        """Drop counters whose window has already elapsed.

        Without this, every distinct (client_ip, email) pair that never logs
        in successfully accumulates forever in `_counters`.
        """
        expired = [
            key
            for key, (_, window_start) in self._counters.items()
            if (now - window_start).total_seconds() > self.window_seconds
        ]
        for key in expired:
            del self._counters[key]

    def reset(self, client_ip: str, email: str) -> None:
        """Reset the counter for a (client_ip, email) pair.

        Args:
            client_ip: Client IP address.
            email: Email being logged in.
        """
        key = (client_ip, email)
        self._counters.pop(key, None)
