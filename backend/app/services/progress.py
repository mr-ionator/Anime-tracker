"""The one place that changes library entries. Manual edits, Stremio sync and imports all go through here
so watch_log (stats), activity events, outbound pushes and recommendation refreshes stay consistent."""

from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import engine, utcnow
from app.models import Anime, Integration, PushQueue, RecCache, SyncEvent, User, UserAnime, WatchLog

PUSH_DEBOUNCE_SECONDS = 20
BACKFILL = "backfill"
BACKFILL_GAP = 3  # completing more than this many episodes at once is treated as past viewing


def display_title(anime: Anime) -> str:
    return anime.title_english or anime.title_romaji or anime.title_native or f"#{anime.id}"


def episode_minutes(anime: Anime, stremio_duration_ms: float | None = None) -> float:
    if stremio_duration_ms and stremio_duration_ms > 60_000:
        return round(stremio_duration_ms / 60_000, 1)
    return float(anime.episode_duration or 24)


async def log_event(
    session: AsyncSession,
    user_id: int,
    kind: str,
    source: str,
    message: str,
    anime_id: int | None = None,
    data: dict | None = None,
) -> None:
    session.add(SyncEvent(user_id=user_id, kind=kind, source=source, message=message[:500], anime_id=anime_id, data=data))


async def mark_recs_stale(session: AsyncSession, user_id: int) -> None:
    row = await session.get(RecCache, user_id)
    if row is None:
        session.add(RecCache(user_id=user_id, payload={}, stale=True))
    else:
        row.stale = True


async def enqueue_push(session: AsyncSession, user_id: int, anime_id: int) -> None:
    """Queue (debounced) pushes to every connected list service."""
    providers = (
        await session.scalars(
            select(Integration.provider).where(
                Integration.user_id == user_id,
                Integration.provider.in_(("anilist", "mal")),
                Integration.enabled.is_(True),
            )
        )
    ).all()
    if not providers:
        return
    due = utcnow() + timedelta(seconds=PUSH_DEBOUNCE_SECONDS)
    insert = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    for provider in providers:
        stmt = insert(PushQueue).values(user_id=user_id, anime_id=anime_id, provider=provider, due_at=due, attempts=0)
        stmt = stmt.on_conflict_do_update(
            index_elements=["user_id", "anime_id", "provider"], set_={"due_at": due, "attempts": 0}
        )
        await session.execute(stmt)


async def after_change(session: AsyncSession, entry: UserAnime, push: bool = True) -> None:
    await mark_recs_stale(session, entry.user_id)
    if push:
        await enqueue_push(session, entry.user_id, entry.anime_id)


def apply_status_dates(entry: UserAnime, new_status: str, when: datetime) -> None:
    if new_status in ("watching", "completed") and entry.started_at is None:
        entry.started_at = when
    if new_status == "completed" and entry.completed_at is None:
        entry.completed_at = when
    if new_status != "completed":
        entry.completed_at = None


async def set_progress(
    session: AsyncSession,
    user: User,
    entry: UserAnime,
    new_progress: int,
    *,
    source: str,
    watched_at: datetime | None = None,
    minutes_per_episode: float | None = None,
    allow_decrease: bool = True,
    log_from: int | None = None,
    push: bool = True,
    events: bool = True,
) -> bool:
    """Set progress, log newly watched episodes, auto-transition status. Returns True if anything changed.

    log_from: lowest episode number to write to watch_log (defaults to previous progress + 1).
    """
    anime = entry.anime
    when = watched_at or utcnow()
    total = anime.episodes
    if total:
        new_progress = min(new_progress, total)
    new_progress = max(0, new_progress)
    old = entry.progress
    if new_progress == old or (new_progress < old and not allow_decrease):
        return False

    minutes = minutes_per_episode if minutes_per_episode is not None else episode_minutes(anime)
    if new_progress > old:
        start = max(old + 1, log_from or 1)
        for ep in range(start, new_progress + 1):
            session.add(
                WatchLog(user_id=user.id, anime_id=anime.id, episode=ep, watched_at=when, minutes=minutes, source=source)
            )
        entry.last_watched_at = max(entry.last_watched_at or when, when)
    else:
        # Correction: forget logged episodes beyond the new progress so stats stay truthful.
        await session.execute(
            delete(WatchLog).where(
                WatchLog.user_id == user.id, WatchLog.anime_id == anime.id, WatchLog.episode > new_progress
            )
        )

    entry.progress = new_progress
    old_status = entry.status
    if new_progress > old:
        if entry.status in ("plan_to_watch", "on_hold", "dropped"):
            entry.status = "watching"
        if total and new_progress >= total and user.setting("auto_complete"):
            entry.status = "completed"
    elif entry.status == "completed" and total and new_progress < total:
        entry.status = "watching"
    apply_status_dates(entry, entry.status, when)

    title = display_title(anime)
    if not events:
        await after_change(session, entry, push=push)
        return True
    if new_progress > old:
        await log_event(session, user.id, "progress", source, f"{title}: episode {new_progress}", anime.id,
                        {"from": old, "to": new_progress})
    if entry.status != old_status:
        await log_event(session, user.id, "status", source, f"{title}: {old_status} → {entry.status}", anime.id)
    await after_change(session, entry, push=push)
    return True


async def set_status(session: AsyncSession, user: User, entry: UserAnime, status: str, *, source: str = "manual") -> None:
    if status == entry.status:
        return
    old = entry.status
    now = utcnow()
    if status == "completed" and entry.anime.episodes and entry.progress < entry.anime.episodes:
        # Completing fills in the remaining episodes. A big jump means "I watched this earlier" (backfill):
        # it counts toward all-time totals but not toward this month's charts, streaks or binges.
        gap = entry.anime.episodes - entry.progress
        fill_source = BACKFILL if gap > BACKFILL_GAP else source
        await set_progress(session, user, entry, entry.anime.episodes, source=fill_source, push=False, events=False)
    entry.status = status
    apply_status_dates(entry, status, now)
    await log_event(session, user.id, "status", source, f"{display_title(entry.anime)}: {old} → {status}", entry.anime_id)
    await after_change(session, entry)


async def get_or_create_entry(
    session: AsyncSession, user_id: int, anime_id: int, *, status: str = "plan_to_watch", source: str = "manual"
) -> tuple[UserAnime, bool]:
    entry = await session.scalar(
        select(UserAnime).where(UserAnime.user_id == user_id, UserAnime.anime_id == anime_id)
    )
    if entry is not None:
        return entry, False
    entry = UserAnime(user_id=user_id, anime_id=anime_id, status=status, progress=0, source=source)
    session.add(entry)
    await session.flush()
    await session.refresh(entry, ["anime"])
    return entry, True
