"""
FlowForge AI - Lightweight in-memory rate limiting and payload size helpers.

This is intentionally simple (a fixed sliding-window counter per key held
in process memory). It is enough to prevent accidental loops/abuse in a
single-process demo deployment; it is NOT a distributed rate limiter.
See SECURITY.md and README.md for the documented limitation.
"""
from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import HTTPException


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str, limit_per_minute: int) -> bool:
        now = time.monotonic()
        window = 60.0
        q = self._hits[key]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= limit_per_minute:
            return False
        q.append(now)
        return True

    def enforce(self, key: str, limit_per_minute: int) -> None:
        if not self.check(key, limit_per_minute):
            raise HTTPException(status_code=429, detail="Rate limit exceeded. Please slow down.")


rate_limiter = RateLimiter()


def enforce_payload_size(raw_bytes: bytes, max_bytes: int, label: str = "payload") -> None:
    if len(raw_bytes) > max_bytes:
        raise HTTPException(status_code=413, detail=f"{label} exceeds the maximum allowed size of {max_bytes} bytes.")
