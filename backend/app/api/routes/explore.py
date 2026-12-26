import hashlib
import json
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from app.api.deps import DB, CurrentUser
from app.api.routes.library import list_ids_for
from app.db import utcnow
from app.models import Anime, AnimeRelation, UserAnime
from app.schemas import anime_to_dict, entry_to_dict, media_to_dict
from app.services import anilist, mal_catalog
from app.services.mal import MALError
from app.services.cache import cached

router = APIRouter(prefix="/api", tags=["explore"])


async def annotate(session: DB, user_id: int, items: list[dict]) -> list[dict]:
    """Attach the user's library state (status/progress/lists) to anime cards."""
    ids = [i["id"] for i in items]
    if not ids:
        return items
    entries = (
        await session.scalars(select(UserAnime).where(UserAnime.user_id == user_id, UserAnime.anime_id.in_(ids)))
    ).all()
    lists = await list_ids_for(session, [e.id for e in entries])
    by_anime = {
        e.anime_id: {"id": e.id, "status": e.status, "progress": e.progress, "score": e.score, "list_ids": lists[e.id]}
        for e in entries
    }
    for item in items:
        item["entry"] = by_anime.get(item["id"])
    return items


def _key(prefix: str, payload: dict) -> str:
    return prefix + hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()


@router.get("/explore/filters")
async def explore_filters(user: CurrentUser, session: DB):
    return await cached(session, "explore:filters", 24 * 3600, anilist.filter_options)


Source = Literal["anilist", "mal"]


async def _mal_sections(session: DB, user_id: int, now) -> list[dict]:
    season, year = anilist.current_season(now)
    nseason, nyear = anilist.next_season(now)
    specs = {
        "top_airing": ("Top airing", {"status": "RELEASING", "sort": "score"}),
        "this_season": (f"Popular this season · {season.title()} {year}",
                        {"season": season, "year": year, "sort": "popularity"}),
        "next_season": (f"Upcoming · {nseason.title()} {nyear}",
                        {"season": nseason, "year": nyear, "sort": "popularity"}),
        "popular": ("Most popular", {"sort": "popularity"}),
        "top_rated": ("Top rated", {"sort": "score"}),
    }
    out = []
    for key, (title, filters) in specs.items():
        async def produce(f=filters):
            return (await mal_catalog.browse(session, per_page=18, **f))[0]

        try:
            cards = await cached(session, _key(f"explore:mal:section:{key}:", filters), 3600, produce)
        except MALError as exc:
            raise HTTPException(502, str(exc)) from exc
        await session.commit()
        out.append({"key": key, "title": title, "filters": filters, "items": await annotate(session, user_id, cards)})
    return out


@router.get("/explore/sections")
async def explore_sections(user: CurrentUser, session: DB, source: Source = "anilist"):
    now = anilist.user_now(user.timezone)
    if source == "mal":
        return await _mal_sections(session, user.id, now)
    season, year = anilist.current_season(now)
    nseason, nyear = anilist.next_season(now)
    specs = {
        "trending": ("Trending now", {"sort": "trending"}),
        "this_season": (f"Popular this season · {season.title()} {year}",
                        {"season": season, "year": year, "sort": "popularity"}),
        "next_season": (f"Upcoming · {nseason.title()} {nyear}",
                        {"season": nseason, "year": nyear, "sort": "popularity"}),
        "popular": ("All-time popular", {"sort": "popularity"}),
        "top_rated": ("Top rated", {"sort": "score"}),
    }
    out = []
    for key, (title, filters) in specs.items():
        variables = anilist.build_explore_variables(per_page=18, **filters)

        async def produce(v=variables):
            return (await anilist.explore(v))["media"]

        try:
            medias = await cached(session, _key(f"explore:section:{key}:", variables), 3600, produce)
        except anilist.AniListError as exc:
            raise HTTPException(502, f"AniList error: {exc}") from exc
        items = await annotate(session, user.id, [media_to_dict(m) for m in medias])
        out.append({"key": key, "title": title, "filters": filters, "items": items})
    return out


@router.get("/explore/search")
async def explore_search(
    user: CurrentUser,
    session: DB,
    q: str | None = None,
    genres: Annotated[list[str] | None, Query()] = None,
    tags: Annotated[list[str] | None, Query()] = None,
    season: str | None = None,
    year: int | None = None,
    formats: Annotated[list[str] | None, Query()] = None,
    status: str | None = None,
    min_score: int | None = None,
    max_score: int | None = None,
    min_episodes: int | None = None,
    max_episodes: int | None = None,
    studio: str | None = None,
    hide_library: bool = False,
    sort: str | None = None,
    page: int = 1,
    per_page: int = 30,
    source: Source = "anilist",
):
    notice = None
    if source == "mal":
        if not any((genres, tags, min_score, max_score, min_episodes, max_episodes, studio)):
            return await _mal_search(session, user.id, q=q, season=season, year=year, formats=formats, status=status,
                                     sort=sort, hide_library=hide_library, page=page, per_page=per_page)
        notice = "MyAnimeList can't filter by genre, tag, score, episodes or studio, so these results are from AniList."
    exclude: list[int] = []
    if hide_library:
        exclude = list((await session.scalars(select(UserAnime.anime_id).where(UserAnime.user_id == user.id))).all())
    try:
        if studio:
            variables = {"studio": studio, "page": page, "per_page": per_page, "sort": sort}

            async def produce():
                return await anilist.explore_by_studio(studio, page, per_page, sort)

            result = await cached(session, _key("explore:studio:", variables), 3600, produce)
            if exclude:
                result = {**result, "media": [m for m in result["media"] if m["id"] not in set(exclude)]}
        else:
            variables = anilist.build_explore_variables(
                page=page, per_page=per_page, search=q, genres=genres, tags=tags, season=season, year=year,
                formats=formats, status=status, min_score=min_score, max_score=max_score,
                min_episodes=min_episodes, max_episodes=max_episodes, exclude_ids=exclude, sort=sort,
            )

            async def produce():
                return await anilist.explore(variables)

            result = await cached(session, _key("explore:search:", variables), 1800, produce)
    except anilist.AniListError as exc:
        raise HTTPException(502, f"AniList error: {exc}") from exc
    items = await annotate(session, user.id, [media_to_dict(m) for m in result["media"]])
    info = result["page_info"]
    return {"items": items, "page": info.get("currentPage", page), "has_next": info.get("hasNextPage", False),
            "total": info.get("total"), "notice": notice}


async def _mal_search(session: DB, user_id: int, *, hide_library: bool, page: int, per_page: int, **filters) -> dict:
    per_page = max(1, min(per_page, 50))

    async def produce():
        cards, has_next = await mal_catalog.browse(session, page=page, per_page=per_page, **filters)
        return {"cards": cards, "has_next": has_next}

    try:
        result = await cached(session, _key("explore:mal:search:", {**filters, "page": page, "per_page": per_page}),
                              1800, produce)
    except MALError as exc:
        raise HTTPException(502, str(exc)) from exc
    await session.commit()
    items = await annotate(session, user_id, result["cards"])
    if hide_library:
        items = [i for i in items if not i["entry"]]
    return {"items": items, "page": page, "has_next": result["has_next"], "total": None, "notice": None}


@router.get("/anime/{anime_id}")
async def anime_detail(anime_id: int, user: CurrentUser, session: DB):
    catalog = await anilist.ensure_anime(session, [anime_id], max_age_days=3)
    anime = catalog.get(anime_id)
    if anime is None:
        raise HTTPException(404, "Anime not found")
    if anime.relations_fetched_at is None or (utcnow() - anime.relations_fetched_at).days > 7:
        try:
            await anilist.refresh_relations(session, anime_id)
        except anilist.AniListError:
            pass
    await session.commit()
    rels = (
        await session.execute(
            select(AnimeRelation, Anime)
            .join(Anime, Anime.id == AnimeRelation.related_id)
            .where(AnimeRelation.anime_id == anime_id)
            .order_by(AnimeRelation.rating.desc())
        )
    ).all()
    relations = [{"kind": r.kind, "anime": anime_to_dict(a)} for r, a in rels if r.kind != "RECOMMENDATION"]
    recs = await annotate(session, user.id, [anime_to_dict(a) for r, a in rels if r.kind == "RECOMMENDATION"][:12])
    entry = await session.scalar(
        select(UserAnime).where(UserAnime.user_id == user.id, UserAnime.anime_id == anime_id)
    )
    entry_dict = None
    if entry:
        lists = await list_ids_for(session, [entry.id])
        entry_dict = entry_to_dict(entry, lists[entry.id])
    return {"anime": anime_to_dict(anime), "entry": entry_dict, "relations": relations, "recommendations": recs}
