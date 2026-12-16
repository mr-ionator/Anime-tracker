"""Background scheduler: Stremio polling, AniList/MAL push queue, recommendation refresh, id-map refresh.

Runs either embedded in the API process (EMBEDDED_WORKER=true, good for dev / single node) or standalone:

    python -m app.worker

All queues live in the database, so no Redis is required. On Postgres a session-level advisory lock
ensures only one scheduler instance is active even if several API/worker replicas are running.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta

from sqlalchemy import and_, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import SessionLocal, engine, utcnow
from app.models import Integration, KVCache, NowPlaying, RecCache, User
from app.services import now_playing

log = logging.getLogger("app.worker")
_tasks: set[asyncio.Task] = set()
ADVISORY_LOCK_ID = 727_001


def run_in_background(name: str, fn: Callable[..., Awaitable], *args) -> None:
    """Fire-and-forget a job with its own DB session (used for imports and first syncs)."""

    async def runner():
        try:
            async with SessionLocal() as session:
                await fn(session, *args)
        except Exception:  # noqa: BLE001
            log.exception("Background job %s failed", name)

    task = asyncio.create_task(runner(), name=name)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def tick_stremio(session: AsyncSession) -> None:
    """Sync everyone every STREMIO_POLL_MINUTES, and people who are watching right now every minute."""
    now = utcnow()
    cutoff = now - timedelta(minutes=get_settings().stremio_poll_minutes)
    watching = select(NowPlaying.user_id).where(NowPlaying.updated_at > now - now_playing.ACTIVE_WINDOW)
    user_ids = (
        await session.scalars(
            select(Integration.user_id)
            .where(
                Integration.provider == "stremio",
                Integration.enabled.is_(True),
                or_(
                    Integration.last_sync_at.is_(None),
                    Integration.last_sync_at < cutoff,
                    and_(Integration.user_id.in_(watching), Integration.last_sync_at < now - timedelta(seconds=55)),
                ),
            )
            .order_by(Integration.last_sync_at.asc().nulls_first())
            .limit(500)
        )
    ).all()
    # Several users at a time, each with its own database session. SQLite can only write one at a time.
    gate = asyncio.Semaphore(1 if session.bind.dialect.name == "sqlite" else 10)
    await asyncio.gather(*(_sync_one(uid, gate) for uid in user_ids))


async def _sync_one(uid: int, gate: asyncio.Semaphore) -> None:
    from app.services.stremio_sync import sync_user

    async with gate, SessionLocal() as session:
        try:
            summary = await sync_user(session, uid)
            if summary.updated:
                log.info("Stremio sync user=%s: %s", uid, summary.updated)
        except Exception:  # noqa: BLE001
            await session.rollback()
            log.exception("Stremio sync failed for user %s", uid)
        # Even on failure, wait before retrying this user.
        integ = await session.scalar(
            select(Integration).where(Integration.user_id == uid, Integration.provider == "stremio")
        )
        if integ:
            integ.last_sync_at = utcnow()
            await session.commit()


async def tick_trackers(session: AsyncSession) -> None:
    """Trakt every 2 minutes (every minute while it reports something playing), Simkl every 5."""
    from app.services import trackers

    now = utcnow()
    trakt_live = select(NowPlaying.user_id).where(NowPlaying.source == "trakt")
    due = or_(
        Integration.last_sync_at.is_(None),
        and_(Integration.provider == "simkl", Integration.last_sync_at < now - timedelta(minutes=5)),
        and_(Integration.provider == "trakt", Integration.last_sync_at < now - timedelta(minutes=2)),
        and_(Integration.provider == "trakt", Integration.user_id.in_(trakt_live),
             Integration.last_sync_at < now - timedelta(seconds=55)),
    )
    rows = (await session.execute(
        select(Integration.user_id, Integration.provider)
        .where(Integration.provider.in_(("trakt", "simkl")), Integration.enabled.is_(True), due)
        .order_by(Integration.last_sync_at.asc().nulls_first()).limit(500)
    )).all()
    gate = asyncio.Semaphore(1 if session.bind.dialect.name == "sqlite" else 10)

    async def one(uid: int, provider: str) -> None:
        async with gate, SessionLocal() as s:
            try:
                await trackers.sync(s, uid, provider)
            except Exception:  # noqa: BLE001
                log.exception("%s sync failed for user %s", provider, uid)

    await asyncio.gather(*(one(uid, p) for uid, p in rows))


async def tick_push(session: AsyncSession) -> None:
    from app.services.list_sync import process_push_queue

    await process_push_queue(session)


async def tick_recs(session: AsyncSession) -> None:
    from app.services import recommend

    user_ids = (await session.scalars(select(RecCache.user_id).where(RecCache.stale.is_(True)).limit(5))).all()
    for uid in user_ids:
        user = await session.get(User, uid)
        if user is None:
            continue
        try:
            await recommend.compute(session, user)
        except Exception:  # noqa: BLE001
            await session.rollback()
            log.exception("Recommendation refresh failed for user %s", uid)


async def tick_idmap(session: AsyncSession) -> None:
    from app.services import matching

    marker = await session.get(KVCache, "idmap:refreshed")
    if marker is not None and marker.expires_at > utcnow() and await matching.id_map_count(session) > 0:
        return
    try:
        await matching.refresh_id_map(session)
    except Exception:  # noqa: BLE001
        await session.rollback()
        log.exception("id map refresh failed")
        return
    marker = await session.get(KVCache, "idmap:refreshed")
    if marker is None:
        session.add(KVCache(key="idmap:refreshed", value={}, expires_at=utcnow() + timedelta(days=1)))
    else:
        marker.expires_at = utcnow() + timedelta(days=1)
    await session.commit()


async def tick_cleanup(session: AsyncSession) -> None:
    from app.services.cache import purge_expired

    await purge_expired(session)


JOBS: list[tuple[str, Callable[[AsyncSession], Awaitable[None]], int]] = [
    ("idmap", tick_idmap, 3600),
    ("stremio", tick_stremio, 60),
    ("trackers", tick_trackers, 60),
    ("push", tick_push, 15),
    ("recs", tick_recs, 30),
    ("cleanup", tick_cleanup, 6 * 3600),
]


async def _acquire_leader_lock():
    """On Postgres, hold an advisory lock so exactly one scheduler runs. Returns the holding connection."""
    if engine.dialect.name != "postgresql":
        return None
    conn = await engine.connect()
    got = (await conn.execute(text("SELECT pg_try_advisory_lock(:id)"), {"id": ADVISORY_LOCK_ID})).scalar()
    if not got:
        await conn.close()
        return False
    return conn


async def run_scheduler(stop: asyncio.Event) -> None:
    lock = await _acquire_leader_lock()
    while lock is False:
        log.info("Another scheduler holds the lock; standing by")
        try:
            await asyncio.wait_for(stop.wait(), timeout=60)
            return
        except TimeoutError:
            lock = await _acquire_leader_lock()
    log.info("Scheduler started")
    last_run: dict[str, float] = {}
    loop = asyncio.get_running_loop()
    try:
        while not stop.is_set():
            for name, job, every in JOBS:
                now = loop.time()
                if now - last_run.get(name, -1e9) < every:
                    continue
                last_run[name] = now
                try:
                    async with SessionLocal() as session:
                        await job(session)
                except Exception:  # noqa: BLE001
                    log.exception("Job %s crashed", name)
            try:
                await asyncio.wait_for(stop.wait(), timeout=5)
            except TimeoutError:
                pass
    finally:
        if lock:
            await lock.close()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    async def _run():
        from app.main import init_db

        await init_db()
        await run_scheduler(asyncio.Event())

    asyncio.run(_run())


if __name__ == "__main__":
    main()
