"""Home screen, stats, recommendations and the activity feed."""

from datetime import date

from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.deps import DB, CurrentUser
from app.api.routes.explore import annotate
from app.api.routes.library import list_ids_for
from app.db import utcnow
from app.models import Anime, Integration, RecCache, RecDismissal, StremioItem, SyncEvent, UserAnime
from app.schemas import anime_to_dict, entry_to_dict
from app.services import recommend
from app.services.stats import compute_stats

router = APIRouter(prefix="/api", tags=["insights"])


async def _recs_payload(session: DB, user, compute_if_missing: bool = True) -> tuple[dict, bool]:
    payload, stale = await recommend.get_cached(session, user)
    if payload is None and compute_if_missing:
        # First visit: build a quick version now; the worker refines it in the background.
        payload = await recommend.compute(session, user, max_fetch=5)
        stale = False
        row = await session.get(RecCache, user.id)
        if row is not None:
            row.stale = True  # let the worker do the full pass
            await session.commit()
    payload = payload or {"recommendations": [], "continue_story": []}
    # Drop anything added/dismissed since the payload was computed.
    taken = set((await session.scalars(select(UserAnime.anime_id).where(UserAnime.user_id == user.id))).all())
    taken |= set((await session.scalars(select(RecDismissal.anime_id).where(RecDismissal.user_id == user.id))).all())
    for key in ("recommendations", "continue_story"):
        payload[key] = [c for c in payload.get(key, []) if c["anime_id"] not in taken]
    return payload, stale


@router.get("/home")
async def home(user: CurrentUser, session: DB):
    watching = (
        await session.scalars(
            select(UserAnime)
            .where(UserAnime.user_id == user.id, UserAnime.status == "watching")
            .order_by(UserAnime.last_watched_at.desc().nulls_last(), UserAnime.updated_at.desc())
            .limit(12)
        )
    ).all()
    airing = (
        await session.scalars(
            select(UserAnime)
            .join(Anime, Anime.id == UserAnime.anime_id)
            .where(
                UserAnime.user_id == user.id,
                UserAnime.status.in_(("watching", "plan_to_watch", "on_hold")),
                Anime.airing_status == "RELEASING",
            )
        )
    ).unique().all()
    airing = sorted(airing, key=lambda e: (e.anime.next_airing or {}).get("airingAt") or 1e12)[:12]
    lists = await list_ids_for(session, [e.id for e in [*watching, *airing]])
    recs, stale = await _recs_payload(session, user)
    for key in ("recommendations", "continue_story"):
        cards = recs.get(key, [])
        annotated = await annotate(session, user.id, [c["anime"] for c in cards])
        recs[key] = [{**c, "anime": a} for c, a in zip(cards, annotated, strict=True)]
    stats = await compute_stats(session, user, utcnow(), "month")
    stremio = await session.scalar(
        select(Integration).where(Integration.user_id == user.id, Integration.provider == "stremio")
    )
    unmatched = await session.scalar(
        select(func.count()).select_from(StremioItem).where(
            StremioItem.user_id == user.id, StremioItem.match_status == "unmatched"
        )
    )
    return {
        "continue_watching": [entry_to_dict(e, lists[e.id]) for e in watching],
        "airing": [entry_to_dict(e, lists[e.id]) for e in airing],
        "recommendations": recs.get("recommendations", [])[:18],
        "continue_story": recs.get("continue_story", []),
        "top_genres": recs.get("top_genres", []),
        "recs_stale": stale,
        "recs_computed_at": recs.get("computed_at"),
        "stats": {
            "this_month": stats["summary"]["this_month"],
            "all_time": stats["summary"]["all_time"],
            "streak": stats["highlights"]["current_streak_days"],
        },
        "stremio": {
            "connected": stremio is not None and stremio.enabled,
            "last_sync_at": stremio.last_sync_at.isoformat() if stremio and stremio.last_sync_at else None,
            "last_error": stremio.last_error if stremio else None,
            "unmatched": unmatched or 0,
        },
    }


@router.get("/stats")
async def stats(
    user: CurrentUser,
    session: DB,
    range: str = "month",  # noqa: A002 - query param name
    start: date | None = None,
    end: date | None = None,
):
    return await compute_stats(session, user, utcnow(), range, start, end)


@router.get("/recommendations")
async def recommendations(user: CurrentUser, session: DB):
    payload, stale = await _recs_payload(session, user)
    for key in ("recommendations", "continue_story"):
        cards = payload.get(key, [])
        annotated = await annotate(session, user.id, [c["anime"] for c in cards])
        payload[key] = [{**c, "anime": a} for c, a in zip(cards, annotated, strict=True)]
    return {**payload, "stale": stale}


@router.post("/recommendations/refresh")
async def refresh_recommendations(user: CurrentUser, session: DB):
    await recommend.compute(session, user, max_fetch=10)
    return await recommendations(user, session)


@router.post("/recommendations/{anime_id}/dismiss", status_code=204)
async def dismiss(anime_id: int, user: CurrentUser, session: DB):
    if await session.get(Anime, anime_id) is None:
        return
    if await session.get(RecDismissal, (user.id, anime_id)) is None:
        session.add(RecDismissal(user_id=user.id, anime_id=anime_id))
    row = await session.get(RecCache, user.id)
    if row is not None:
        row.stale = True
    await session.commit()


@router.get("/activity")
async def activity(user: CurrentUser, session: DB, limit: int = 50, before: int | None = None):
    stmt = select(SyncEvent).where(SyncEvent.user_id == user.id)
    if before:
        stmt = stmt.where(SyncEvent.id < before)
    events = (await session.scalars(stmt.order_by(SyncEvent.id.desc()).limit(min(limit, 200)))).all()
    anime_ids = {e.anime_id for e in events if e.anime_id}
    animes = {a.id: a for a in (await session.scalars(select(Anime).where(Anime.id.in_(anime_ids)))).all()} \
        if anime_ids else {}
    return [
        {
            "id": e.id,
            "kind": e.kind,
            "source": e.source,
            "message": e.message,
            "created_at": e.created_at.isoformat(),
            # A link back to the source, where its terms ask for one (Simkl).
            "url": (e.data or {}).get("url") if isinstance(e.data, dict) else None,
            "anime": anime_to_dict(animes[e.anime_id]) if e.anime_id in animes else None,
        }
        for e in events
    ]
