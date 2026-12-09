"""Tiny DB-backed TTL cache (works across API + worker processes without Redis)."""

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utcnow
from app.models import KVCache


async def cached(session: AsyncSession, key: str, ttl_seconds: int, producer: Callable[[], Awaitable[Any]]) -> Any:
    row = await session.get(KVCache, key)
    if row is not None and row.expires_at > utcnow():
        return row.value
    value = await producer()
    if row is None:
        session.add(KVCache(key=key, value=value, expires_at=utcnow() + timedelta(seconds=ttl_seconds)))
    else:
        row.value = value
        row.expires_at = utcnow() + timedelta(seconds=ttl_seconds)
    await session.commit()
    return value


async def purge_expired(session: AsyncSession) -> None:
    await session.execute(delete(KVCache).where(KVCache.expires_at < utcnow()))
    await session.commit()
