"""HTTP client abstraction used by discovery and scraper drivers.

A thin ``HttpClient`` protocol lets the package stay decoupled from
``httpx``; the production adapter wraps ``httpx.Client`` with a small
retry policy, and a ``FakeHttpClient`` is provided for deterministic tests.
"""

from __future__ import annotations

import json as _json
import random
import time
from dataclasses import dataclass
from typing import Any, Mapping, Protocol


@dataclass(frozen=True)
class HttpResponse:
    """Minimal HTTP response shape consumed by the package."""

    status_code: int
    final_url: str
    headers: Mapping[str, str]
    content: bytes

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> Any:
        return _json.loads(self.text)


class HttpClient(Protocol):
    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse: ...


@dataclass
class RetryPolicy:
    max_attempts: int = 3
    base_delay_seconds: float = 0.5
    max_delay_seconds: float = 8.0
    retry_status: frozenset[int] = frozenset({429, 500, 502, 503, 504})


def _backoff_delay(attempt: int, policy: RetryPolicy) -> float:
    exp = policy.base_delay_seconds * (2.0 ** (attempt - 1))
    capped = min(exp, policy.max_delay_seconds)
    return capped * (0.5 + random.random() * 0.5)


class HttpxClient:
    """``httpx.Client`` wrapper with a small retry policy.

    ``httpx`` is imported lazily so package consumers that only use
    ``FakeHttpClient`` do not pay the import cost (and so tests do not need
    network libs installed in unusual environments).
    """

    def __init__(
        self,
        *,
        timeout_seconds: float = 30.0,
        default_headers: Mapping[str, str] | None = None,
        retry_policy: RetryPolicy | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        import httpx

        self._client = httpx.Client(
            timeout=timeout_seconds,
            follow_redirects=True,
            headers=dict(default_headers) if default_headers else None,
        )
        self._retry_policy = retry_policy or RetryPolicy()
        self._sleep = sleep
        self._httpx = httpx

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpxClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
        last_exc: Exception | None = None
        for attempt in range(1, self._retry_policy.max_attempts + 1):
            try:
                response = self._client.get(url, headers=headers)
            except (self._httpx.TimeoutException, self._httpx.TransportError) as exc:
                last_exc = exc
                if attempt == self._retry_policy.max_attempts:
                    raise
                self._sleep(_backoff_delay(attempt, self._retry_policy))
                continue
            if response.status_code in self._retry_policy.retry_status:
                if attempt == self._retry_policy.max_attempts:
                    return HttpResponse(
                        status_code=response.status_code,
                        final_url=str(response.url),
                        headers=dict(response.headers),
                        content=response.content,
                    )
                self._sleep(_backoff_delay(attempt, self._retry_policy))
                continue
            return HttpResponse(
                status_code=response.status_code,
                final_url=str(response.url),
                headers=dict(response.headers),
                content=response.content,
            )
        # Should not be reachable, but keeps mypy/strict happy.
        assert last_exc is not None
        raise last_exc


class FakeHttpClient:
    """In-memory HTTP client for tests. Records all calls made."""

    def __init__(self, responses: Mapping[str, HttpResponse | Exception] | None = None) -> None:
        self._responses: dict[str, HttpResponse | Exception] = dict(responses or {})
        self.calls: list[tuple[str, Mapping[str, str] | None]] = []

    def register(self, url: str, response: HttpResponse | Exception) -> None:
        self._responses[url] = response

    def register_json(
        self,
        url: str,
        payload: Any,
        *,
        status_code: int = 200,
        final_url: str | None = None,
    ) -> None:
        body = _json.dumps(payload).encode("utf-8")
        self._responses[url] = HttpResponse(
            status_code=status_code,
            final_url=final_url or url,
            headers={"content-type": "application/json"},
            content=body,
        )

    def get(self, url: str, *, headers: Mapping[str, str] | None = None) -> HttpResponse:
        self.calls.append((url, headers))
        if url not in self._responses:
            raise AssertionError(f"FakeHttpClient: no response registered for {url!r}")
        result = self._responses[url]
        if isinstance(result, Exception):
            raise result
        return result
