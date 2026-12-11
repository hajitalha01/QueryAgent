"""
Small in-memory sliding-window rate limiter.

It is per server process, which is fine for a single uvicorn worker (local
development, FYP demo). For several workers or servers, replace the storage
with Redis. OTP attempt limits and resend cooldowns are enforced in the
database, so those stay correct with several workers.
"""

import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

from app.core.config import settings


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window_seconds: int) -> int | None:
        """
        Record a request. Returns None when allowed, otherwise the number of
        seconds the caller should wait.
        """
        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            bucket = self._hits[key]

            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                return max(1, int(bucket[0] + window_seconds - now) + 1)

            bucket.append(now)

            if len(self._hits) > 10000:
                self._purge(cutoff)

            return None

    def _purge(self, cutoff: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]:
            del self._hits[key]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()


def client_ip(request: Request) -> str:
    if settings.TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()

    return request.client.host if request.client else "unknown"


def rate_limit(name: str, limit: int, window_seconds: int):
    """FastAPI dependency: limit requests per client IP for one route group."""

    def dependency(request: Request) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return

        retry_after = limiter.hit(
            f"{name}:{client_ip(request)}",
            limit,
            window_seconds
        )

        if retry_after is not None:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please try again later.",
                headers={"Retry-After": str(retry_after)}
            )

    return dependency


def rate_limit_key(name: str, key: str, limit: int, window_seconds: int) -> None:
    """Same limiter keyed by something else (for example the user id)."""
    if not settings.RATE_LIMIT_ENABLED:
        return

    retry_after = limiter.hit(f"{name}:{key}", limit, window_seconds)

    if retry_after is not None:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many requests. Please try again later.",
            headers={"Retry-After": str(retry_after)}
        )
