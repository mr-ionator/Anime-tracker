"""Tracks what each user is watching right now.

Two signals feed it: the addon (Stremio asks it for subtitles the moment an episode starts) and the
regular Stremio sync, which reads the position Stremio last saved. Between them the position is
estimated from the clock, so the seek bar moves smoothly and corrects itself on each saved position.
"""

from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utcnow
from app.models import Anime, NowPlaying

DEFAULT_EPISODE_S = 24 * 60
# A saved position this recent means the user is (or was just) watching.
RECENT = timedelta(minutes=10)
# Poll a user's Stremio every minute while they watch.
ACTIVE_WINDOW = timedelta(minutes=40)


def duration_of(np: NowPlaying, anime: Anime | None) -> float:
    return np.duration_s or ((anime.episode_duration * 60) if anime and anime.episode_duration else DEFAULT_EPISODE_S)


def estimate(np: NowPlaying, duration: float, now: datetime) -> float:
    if np.paused:
        return min(np.position_s, duration)
    return min(duration, np.position_s + max(0.0, (now - np.position_at).total_seconds()))


def is_active(np: NowPlaying | None, duration: float, now: datetime) -> bool:
    if np is None:
        return False
    if np.paused:
        return now - np.position_at < timedelta(minutes=45)
    left = max(0.0, duration - np.position_s)
    return now < np.position_at + timedelta(seconds=left) + timedelta(minutes=20)


async def started(session: AsyncSession, user_id: int, anime: Anime, episode: int, video_id: str) -> NowPlaying:
    """The addon saw playback start."""
    now = utcnow()
    np = await session.get(NowPlaying, user_id)
    if np and np.anime_id == anime.id and np.episode == episode and is_active(np, duration_of(np, anime), now):
        np.updated_at = now  # reopened the same episode: keep the position we know
        return np
    if np is None:
        np = NowPlaying(user_id=user_id)
        session.add(np)
    np.anime_id, np.episode, np.video_id, np.source = anime.id, episode, video_id, "addon"
    np.started_at = np.position_at = np.updated_at = now
    np.position_s, np.duration_s, np.paused = 0.0, None, False
    return np


async def observed(session: AsyncSession, user_id: int, anime_id: int, episode: int, video_id: str,
                   offset_ms: float | None, duration_ms: float | None, saved_at: datetime | None) -> None:
    """Stremio reported a saved position for this episode."""
    now = utcnow()
    if saved_at is None or offset_ms is None or now - saved_at > RECENT:
        return
    position = max(0.0, offset_ms / 1000)
    duration = duration_ms / 1000 if duration_ms and duration_ms > 60_000 else None
    np = await session.get(NowPlaying, user_id)
    same = np is not None and np.anime_id == anime_id and np.episode == episode
    if not same:
        if duration and position >= duration * 0.97:
            return  # finished before we noticed; nothing is playing
        if np is None:
            np = NowPlaying(user_id=user_id)
            session.add(np)
        np.anime_id, np.episode, np.video_id, np.source = anime_id, episode, video_id, "stremio"
        np.started_at = saved_at
    else:
        # The same position saved twice, a while apart, means playback is paused.
        np.paused = abs(position - np.position_s) < 1 and saved_at - np.position_at > timedelta(seconds=60)
        if not np.paused and abs(position - np.position_s) < 1:
            return
    np.position_s, np.position_at, np.updated_at = position, saved_at, now
    np.duration_s = duration or np.duration_s


def remaining_episodes(anime: Anime, episode: int) -> tuple[int | None, str]:
    """Episodes after this one that could be binged now: the rest of the season, or what's aired so far."""
    if anime.airing_status == "RELEASING" and anime.next_airing and anime.next_airing.get("episode"):
        return max(0, int(anime.next_airing["episode"]) - 1 - episode), "aired"
    if anime.episodes:
        return max(0, anime.episodes - episode), "season"
    return None, "season"


async def live(session: AsyncSession, user_id: int, anime_id: int, episode: int, video_id: str,
               started: datetime, ends: datetime, *, source: str) -> None:
    """A service that reports start and expected end (Trakt): position comes from the clock."""
    np = await session.get(NowPlaying, user_id)
    if np is None:
        np = NowPlaying(user_id=user_id)
        session.add(np)
    np.anime_id, np.episode, np.video_id, np.source = anime_id, episode, video_id, source
    np.started_at = np.position_at = started
    np.position_s, np.paused = 0.0, False
    np.duration_s = max(60.0, (ends - started).total_seconds())
    np.updated_at = utcnow()
