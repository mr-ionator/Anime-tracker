"""Pull watch progress from a user's Stremio library into their tracker."""

import logging
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import utcnow
from app.models import Integration, StremioItem, StremioOverride, User
from app.services import anilist, matching, now_playing
from app.services.crypto import decrypt
from app.services.progress import after_change, display_title, episode_minutes, get_or_create_entry, log_event, set_progress
from app.services.stremio import (
    StremioAuthError,
    StremioClient,
    StremioError,
    is_watched,
    parse_stremio_time,
    parse_video_id,
    watch_ratio,
)

log = logging.getLogger(__name__)


@dataclass
class SyncSummary:
    checked: int = 0
    changed: int = 0
    updated: list[str] = field(default_factory=list)
    unmatched: int = 0
    error: str | None = None

    def as_dict(self) -> dict:
        return {
            "checked": self.checked,
            "changed": self.changed,
            "updated": self.updated,
            "unmatched": self.unmatched,
            "error": self.error,
        }


def progress_target(episode: int, watched_now: bool) -> int:
    """Highest episode we can say was finished, given the episode Stremio is currently on.

    Being on episode N implies 1..N-1 are done (Stremio moves to the next episode after you finish one);
    N itself counts once the watched threshold is reached or it is flagged watched.
    """
    return episode if watched_now else episode - 1


async def apply_watch(
    session: AsyncSession,
    user: User,
    anime_id: int,
    episode: int,
    watched_now: bool,
    *,
    first_seen: bool,
    watched_at: datetime | None,
    duration_ms: float | None,
    summary: SyncSummary | None = None,
) -> None:
    catalog = await anilist.ensure_anime(session, [anime_id])
    anime = catalog.get(anime_id)
    if anime is None:
        return
    target = progress_target(episode, watched_now)
    entry, created = await get_or_create_entry(session, user.id, anime_id, status="watching", source="stremio")
    if created:
        entry.started_at = watched_at or utcnow()
        await log_event(session, user.id, "added", "stremio", f"Added {display_title(anime)} from Stremio", anime_id)
    elif entry.status == "plan_to_watch":
        entry.status = "watching"
        entry.started_at = entry.started_at or watched_at or utcnow()
    if watched_at and (entry.last_watched_at is None or watched_at > entry.last_watched_at):
        entry.last_watched_at = watched_at

    if target > entry.progress:
        changed = await set_progress(
            session,
            user,
            entry,
            target,
            source="stremio",
            watched_at=watched_at,
            minutes_per_episode=episode_minutes(anime, duration_ms),
            allow_decrease=False,
            # On the very first sync of an item we don't know when earlier episodes were watched;
            # only log the episode we have evidence for so this month's stats aren't inflated.
            log_from=target if first_seen else None,
        )
        if changed and summary is not None:
            summary.updated.append(f"{display_title(anime)} → ep {entry.progress}")
    elif created:
        await after_change(session, entry)


async def sync_user(session: AsyncSession, user_id: int) -> SyncSummary:
    summary = SyncSummary()
    integ = await session.scalar(
        select(Integration).where(Integration.user_id == user_id, Integration.provider == "stremio")
    )
    user = await session.get(User, user_id)
    if integ is None or user is None or not integ.enabled:
        summary.error = "Stremio is not connected"
        return summary

    try:
        client = StremioClient(decrypt(integ.encrypted_token))
        meta = await client.library_meta()
        existing = {
            si.stremio_id: si
            for si in (await session.scalars(select(StremioItem).where(StremioItem.user_id == user_id))).all()
        }
        summary.checked = len(meta)
        changed_ids = [iid for iid, mtime in meta if iid not in existing or existing[iid].last_mtime != mtime]
        mtimes = dict(meta)
        items = await client.library_items(changed_ids) if changed_ids else []
    except StremioAuthError as exc:
        integ.last_error = "Stremio rejected the auth key. Paste a fresh one from Stremio Web."
        await log_event(session, user_id, "error", "stremio", integ.last_error, data={"detail": str(exc)})
        await session.commit()
        summary.error = integ.last_error
        return summary
    except (StremioError, ValueError, OSError) as exc:
        integ.last_error = f"Stremio sync failed: {exc}"[:500]
        await session.commit()
        summary.error = integ.last_error
        return summary

    # Oldest first, so the activity feed and watch log come out in order.
    items.sort(key=lambda it: str((it.get("state") or {}).get("lastWatched") or ""))
    threshold = get_settings().watched_threshold
    for item in items:
        try:
            await _process_item(session, user, item, existing, mtimes, threshold, summary)
        except Exception as exc:  # noqa: BLE001 - one bad item must not block the rest
            log.exception("Failed to process Stremio item %s", item.get("_id"))
            await log_event(session, user_id, "error", "stremio", f"Could not process {item.get('name')}: {exc}")
    summary.changed = len(items)
    await resort_unplayed(session, user_id)
    integ.last_sync_at = utcnow()
    integ.last_error = None
    await session.commit()
    return summary


async def _process_item(
    session: AsyncSession,
    user: User,
    item: dict,
    existing: dict[str, StremioItem],
    mtimes: dict[str, str],
    threshold: float,
    summary: SyncSummary,
) -> None:
    item_id = str(item.get("_id"))
    si = existing.get(item_id)
    first_seen = si is None
    if si is None:
        si = StremioItem(user_id=user.id, stremio_id=item_id, match_status="unmatched")
        session.add(si)
        existing[item_id] = si
    si.name = item.get("name")
    si.type = item.get("type")
    si.poster = item.get("poster")
    si.last_mtime = mtimes.get(item_id, si.last_mtime)

    state = item.get("state") or {}
    video_id = state.get("video_id") or (item_id if item.get("type") == "movie" else None)
    watched_at = parse_stremio_time(state.get("lastWatched"))
    if si.match_status == "ignored":
        return  # the user hid it
    if not video_id or watched_at is None:  # in the library, never played
        if first_seen or si.match_status == "unmatched":
            await _sort_unplayed(session, si)
        return

    parsed = parse_video_id(item_id, video_id)
    ratio = watch_ratio(state)
    activity_changed = si.last_video_id != video_id or (si.last_ratio or 0) != ratio or first_seen
    si.last_video_id = video_id
    si.last_season = parsed.season
    si.last_episode = parsed.episode
    si.last_ratio = ratio
    si.last_watched_at = watched_at
    if not activity_changed:
        return

    match = await matching.resolve(session, user.id, item_id, parsed)
    si.match_status = match.status
    si.matched_anime_id = match.anime_id
    if match.status == "unmatched":
        summary.unmatched += 1
        await log_event(
            session, user.id, "match_needed", "stremio",
            f"Couldn't identify “{si.name}” — link it in Needs matching", data={"stremio_id": item_id},
        )
        return
    if match.status != "matched" or match.anime_id is None:
        return

    episode = parsed.episode - match.episode_offset
    if episode < 1:
        return
    await anilist.ensure_anime(session, [match.anime_id])
    await now_playing.observed(session, user.id, match.anime_id, episode, video_id, state.get("timeOffset"),
                               state.get("duration"), watched_at)
    await apply_watch(
        session,
        user,
        match.anime_id,
        episode,
        is_watched(state, threshold),
        first_seen=first_seen,
        watched_at=watched_at,
        duration_ms=state.get("duration"),
        summary=summary,
    )


async def _sort_unplayed(session: AsyncSession, si: StremioItem) -> None:
    found = await matching.known_anime(session, si.stremio_id)
    si.match_status = found.status
    si.matched_anime_id = found.anime_id


async def resort_unplayed(session: AsyncSession, user_id: int) -> None:
    """Library items that were never played used to be filed under Needs matching. Sort them properly."""
    stale = (await session.scalars(select(StremioItem).where(
        StremioItem.user_id == user_id, StremioItem.match_status == "unmatched",
        StremioItem.last_video_id.is_(None)))).all()
    for si in stale:
        await _sort_unplayed(session, si)


async def resolve_manually(
    session: AsyncSession, user: User, item: StremioItem, anime_id: int, episode_offset: int = 0
) -> None:
    """User linked an unmatched Stremio item to an anime; remember it and apply the last-seen progress."""
    season = item.last_season if item.last_season is not None else -1
    override = await session.scalar(
        select(StremioOverride).where(
            StremioOverride.user_id == user.id,
            StremioOverride.stremio_id == item.stremio_id,
            StremioOverride.season == season,
        )
    )
    if override is None:
        override = StremioOverride(user_id=user.id, stremio_id=item.stremio_id, season=season)
        session.add(override)
    override.anime_id = anime_id
    override.episode_offset = episode_offset
    item.match_status = "matched"
    item.matched_anime_id = anime_id
    if item.last_episode:
        episode = item.last_episode - episode_offset
        if episode >= 1:
            await apply_watch(
                session,
                user,
                anime_id,
                episode,
                (item.last_ratio or 0) >= get_settings().watched_threshold,
                first_seen=True,
                watched_at=item.last_watched_at,
                duration_ms=None,
            )
