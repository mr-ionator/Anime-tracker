"""Small in-memory rate limit for sign-in endpoints (one API process)."""

import time
from collections import defaultdict, deque

from fastapi import Depends, HTTPException, Request

from app.config import get_settings

_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def reset() -> None:
    _hits.clear()


def limit(bucket: str, max_calls: int, window_seconds: int = 300):
    async def check(request: Request) -> None:
        header = get_settings().client_ip_header
        ip = (request.headers.get(header) if header else None) or (request.client.host if request.client else "?")
        now = time.monotonic()
        hits = _hits[(bucket, ip)]
        while hits and hits[0] <= now - window_seconds:
            hits.popleft()
        if len(hits) >= max_calls:
            raise HTTPException(429, "Too many attempts. Wait a few minutes and try again.")
        hits.append(now)

    return Depends(check)
