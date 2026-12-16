"""A small sliding-window rate limiter keyed by client IP."""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import Callable

from starlette.requests import Request


def client_ip(request: Request) -> str:
    """The caller's IP. Render sits behind a proxy, so read X-Forwarded-For first.

    The first address in the header is the original client. A client can put a
    fake value there, so this limit is a courtesy guard, not a security control.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    first = forwarded.split(",")[0].strip()
    if first:
        return first
    return request.client.host if request.client else "unknown"


class RateLimiter:
    def __init__(
        self, max_requests: int, window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._max = max_requests
        self._window = window_seconds
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def check(self, key: str) -> float:
        """Record a request. Return 0 if allowed, else seconds until it would be."""
        now = self._clock()
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and hits[0] <= now - self._window:
                hits.popleft()
            if len(hits) >= self._max:
                return max(hits[0] + self._window - now, 1.0)
            hits.append(now)
            return 0.0

    def cleanup(self) -> None:
        now = self._clock()
        with self._lock:
            for key in [k for k, h in self._hits.items() if not h or h[-1] <= now - self._window]:
                del self._hits[key]
