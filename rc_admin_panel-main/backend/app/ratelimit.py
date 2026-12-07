"""Tiny in-memory sliding-window rate limiter keyed by (bucket, client IP)."""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import Request

from .errors import ApiError


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)

    def hit(self, bucket: str, key: str, limit_per_min: int) -> None:
        if limit_per_min <= 0:
            return
        now = time.monotonic()
        q = self._hits[(bucket, key)]
        while q and now - q[0] > 60.0:
            q.popleft()
        if len(q) >= limit_per_min:
            retry = max(1, int(60 - (now - q[0])) + 1)
            raise ApiError("RATE_LIMITED", retry_after_s=retry)
        q.append(now)
        if len(self._hits) > 10_000:  # keep memory bounded
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] > 60.0]:
                self._hits.pop(k, None)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"
