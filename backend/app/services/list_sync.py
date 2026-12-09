"""Two-way plumbing for AniList / MyAnimeList: outbound pushes (queued) and one-time imports."""

import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utcnow
from app.models import Integration, PushQueue, User, UserAnime
from app.services import anilist, mal
from app.services.crypto import decrypt, encrypt
from app.services.progress import apply_status_dates, get_or_create_entry, log_event, mark_recs_stale, set_progress

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 8


async def get_token(session: AsyncSession, integ: Integration) -> str:
    """Return a valid access token, refreshing MAL tokens when they are about to expire."""
    if integ.provider == "mal" and integ.expires_at and integ.expires_at <= utcnow() and integ.encrypted_refresh:
        data = await mal.refresh(decrypt(integ.encrypted_refresh))
        integ.encrypted_token = encrypt(data["access_token"])
        if data.get("refresh_token"):
            integ.encrypted_refresh = encrypt(data["refresh_token"])
        integ.expires_at = data["expires_at"]
        await session.flush()
    return decrypt(integ.encrypted_token)


async def _push_one(session: AsyncSession, job: PushQueue, integ: Integration) -> None:
    token = await get_token(session, integ)
    entry = await session.scalar(
        select(UserAnime).where(UserAnime.user_id == job.user_id, UserAnime.anime_id == job.anime_id)
    )
    if entry is None:
        # Removed from the tracker. We deliberately don't delete entries on the user's AniList/MAL lists.
        return
    if integ.provider == "anilist":
        await anilist.save_entry(token, job.anime_id, entry.status, entry.progress, entry.score)
        return
    # MAL needs the MAL id
    mal_id = entry.anime.mal_id
    if mal_id is None:
        return  # Not on MAL (e.g. some ONAs); nothing to do.
    await mal.update_status(token, mal_id, entry.status, entry.progress, entry.score)


async def process_push_queue(session: AsyncSession, limit: int = 25) -> int:
    jobs = (
        await session.scalars(select(PushQueue).where(PushQueue.due_at <= utcnow()).order_by(PushQueue.due_at).limit(limit))
    ).all()
    done = 0
    for job in jobs:
        integ = await session.scalar(
            select(Integration).where(
                Integration.user_id == job.user_id, Integration.provider == job.provider, Integration.enabled.is_(True)
            )
        )
        if integ is None:
            await session.delete(job)
            continue
        try:
            await _push_one(session, job, integ)
            await session.delete(job)
            integ.last_sync_at = utcnow()
            integ.last_error = None
            done += 1
        except (mal.MALAuthError,) as exc:
            integ.last_error = "MyAnimeList authorization expired — reconnect it."
            await log_event(session, job.user_id, "error", job.provider, integ.last_error, job.anime_id, {"detail": str(exc)})
            await session.delete(job)
        except Exception as exc:  # noqa: BLE001
            job.attempts += 1
            job.last_error = str(exc)[:500]
            if job.attempts >= MAX_ATTEMPTS:
                integ.last_error = f"Push failed repeatedly: {exc}"[:500]
                await log_event(session, job.user_id, "error", job.provider, integ.last_error, job.anime_id)
                await session.delete(job)
            else:
                job.due_at = utcnow() + timedelta(minutes=min(2**job.attempts, 360))
        await session.commit()
    return done


# ---------------------------------------------------------------- imports


def _fuzzy_date(d: dict | None) -> datetime | None:
    if not d or not d.get("year"):
        return None
    return datetime(d["year"], d.get("month") or 1, d.get("day") or 1, 12, tzinfo=timezone.utc)


def _iso_date(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        parts = [int(p) for p in s[:10].split("-")]
        while len(parts) < 3:
            parts.append(1)
        return datetime(parts[0], parts[1], parts[2], 12, tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


async def _import_entry(
    session: AsyncSession,
    user: User,
    anime_id: int,
    status: str,
    progress: int,
    score: float | None,
    started: datetime | None,
    completed: datetime | None,
    updated: datetime | None,
    source: str,
) -> bool:
    """Merge an external entry into the library. Never lowers progress the user already has."""
    entry, created = await get_or_create_entry(session, user.id, anime_id, status=status, source=source)
    changed = created
    if score and not entry.score:
        entry.score = score
        changed = True
    if progress > entry.progress:
        # Backdate the logged episodes to when the user actually watched them, if known.
        when = completed or updated or started
        await set_progress(session, user, entry, progress, source="import", watched_at=when, push=False, events=False)
        changed = True
    if created or entry.status == "plan_to_watch":
        entry.status = status
    entry.started_at = entry.started_at or started
    if entry.status == "completed":
        entry.completed_at = completed or entry.completed_at or updated
    apply_status_dates(entry, entry.status, completed or updated or utcnow())
    return changed


async def import_anilist(session: AsyncSession, user: User, integ: Integration) -> int:
    token = await get_token(session, integ)
    entries = await anilist.fetch_user_list(token, int(integ.external_user_id or 0))
    await anilist.upsert_media(session, [e["media"] for e in entries])
    count = 0
    for e in entries:
        status = anilist.ANILIST_TO_STATUS.get(e["status"], "plan_to_watch")
        updated = datetime.fromtimestamp(e["updatedAt"], tz=timezone.utc) if e.get("updatedAt") else None
        if await _import_entry(
            session, user, e["media"]["id"], status, e.get("progress") or 0, e.get("score") or None,
            _fuzzy_date(e.get("startedAt")), _fuzzy_date(e.get("completedAt")), updated, "anilist",
        ):
            count += 1
    await log_event(session, user.id, "import", "anilist", f"Imported {count} entries from AniList")
    await mark_recs_stale(session, user.id)
    await session.commit()
    return count


async def import_mal(session: AsyncSession, user: User, integ: Integration) -> int:
    token = await get_token(session, integ)
    entries = await mal.fetch_user_list(token)
    mal_ids = [e["node"]["id"] for e in entries]
    medias = await anilist.fetch_media_by_mal_ids(mal_ids)
    await anilist.upsert_media(session, medias)
    by_mal = {m["idMal"]: m["id"] for m in medias if m.get("idMal")}
    count = 0
    skipped = 0
    for e in entries:
        anime_id = by_mal.get(e["node"]["id"])
        if anime_id is None:
            skipped += 1
            continue
        ls = e.get("list_status") or {}
        status = mal.MAL_TO_STATUS.get(ls.get("status", ""), "plan_to_watch")
        updated = None
        if ls.get("updated_at"):
            try:
                updated = datetime.fromisoformat(ls["updated_at"].replace("Z", "+00:00"))
            except ValueError:
                updated = None
        if await _import_entry(
            session, user, anime_id, status, ls.get("num_episodes_watched") or 0, ls.get("score") or None,
            _iso_date(ls.get("start_date")), _iso_date(ls.get("finish_date")), updated, "mal",
        ):
            count += 1
    msg = f"Imported {count} entries from MyAnimeList"
    if skipped:
        msg += f" ({skipped} not found on AniList)"
    await log_event(session, user.id, "import", "mal", msg)
    await mark_recs_stale(session, user.id)
    await session.commit()
    return count


async def clear_queue_for(session: AsyncSession, user_id: int, provider: str) -> None:
    await session.execute(delete(PushQueue).where(PushQueue.user_id == user_id, PushQueue.provider == provider))
