"""Browsing MyAnimeList's own rankings, seasons and search (public API, needs only the client id).

Results keep MAL's score and rank but are keyed by AniList id, like the rest of the catalog, so they can
be added to a library and opened like any other anime.
"""

from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Anime, IdMap
from app.services import anilist
from app.services.mal import API, MALError

FIELDS = ("id,title,main_picture,alternative_titles,mean,rank,popularity,num_list_users,num_episodes,media_type,"
          "status,start_season,genres,average_episode_duration,studios,rating")
FORMATS = {"tv": "TV", "movie": "MOVIE", "ova": "OVA", "ona": "ONA", "special": "SPECIAL", "tv_special": "SPECIAL",
           "music": "MUSIC", "pv": "SPECIAL", "cm": "SPECIAL"}
STATUSES = {"currently_airing": "RELEASING", "finished_airing": "FINISHED", "not_yet_aired": "NOT_YET_RELEASED"}
# MAL ranking lists that match one of our formats or airing statuses exactly.
RANKING_BY_FORMAT = {"TV": "tv", "MOVIE": "movie", "OVA": "ova", "SPECIAL": "special"}
RANKING_BY_STATUS = {"RELEASING": "airing", "NOT_YET_RELEASED": "upcoming"}
# Filters MAL's API can't do; asking for them shows AniList results instead.
ANILIST_ONLY = ("genres", "tags", "min_score", "max_score", "min_episodes", "max_episodes", "studio")


def available() -> bool:
    return bool(get_settings().mal_client_id)


async def _get(path: str, params: dict) -> dict:
    if not available():
        raise MALError("MyAnimeList browsing needs MAL_CLIENT_ID on the server")
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(f"{API}{path}", params={**params, "fields": FIELDS, "nsfw": "false"},
                                headers={"X-MAL-CLIENT-ID": get_settings().mal_client_id})
    if resp.status_code >= 400:
        raise MALError(f"MyAnimeList returned {resp.status_code}")
    return resp.json()


async def fetch_page(*, q: str | None = None, season: str | None = None, year: int | None = None,
                     ranking: str = "all", season_sort: str = "anime_num_list_users",
                     page: int = 1, per_page: int = 30) -> tuple[list[dict], bool]:
    """Raw MAL entries for one page, and whether there are more."""
    paging = {"limit": per_page, "offset": (max(1, page) - 1) * per_page}
    if q:
        data = await _get("/anime", {"q": q[:64], **paging})
    elif season and year:
        data = await _get(f"/anime/season/{year}/{season.lower()}", {"sort": season_sort, **paging})
    else:
        data = await _get("/anime/ranking", {"ranking_type": ranking, **paging})
    nodes = [d["node"] for d in data.get("data", []) if d["node"].get("rating") != "rx"]
    return nodes, bool((data.get("paging") or {}).get("next"))


async def anilist_ids(session: AsyncSession, mal_ids: list[int]) -> dict[int, int]:
    """MAL id -> AniList id, from the id map and catalog first and AniList only for what's missing."""
    found: dict[int, int] = {}
    if not mal_ids:
        return found
    for mal_id, al_id in (await session.execute(
            select(IdMap.mal_id, IdMap.anilist_id).where(IdMap.mal_id.in_(mal_ids), IdMap.anilist_id.is_not(None))
    )).all():
        found.setdefault(mal_id, al_id)
    missing = [m for m in mal_ids if m not in found]
    if missing:
        for mal_id, al_id in (await session.execute(
                select(Anime.mal_id, Anime.id).where(Anime.mal_id.in_(missing)))).all():
            found.setdefault(mal_id, al_id)
    missing = [m for m in mal_ids if m not in found]
    if missing:
        try:
            medias = await anilist.fetch_media_by_mal_ids(missing)
        except anilist.AniListError:
            medias = []
        await anilist.upsert_media(session, medias)
        for m in medias:
            if m.get("idMal"):
                found.setdefault(m["idMal"], m["id"])
    return found


def to_card(node: dict, anilist_id: int) -> dict[str, Any]:
    """Same shape as `media_to_dict`, with MAL's numbers."""
    alt = node.get("alternative_titles") or {}
    picture = node.get("main_picture") or {}
    start = node.get("start_season") or {}
    duration = node.get("average_episode_duration")
    return {
        "id": anilist_id,
        "mal_id": node["id"],
        "title": alt.get("en") or node.get("title"),
        "title_romaji": node.get("title"),
        "title_english": alt.get("en") or None,
        "title_native": alt.get("ja") or None,
        "poster": picture.get("large") or picture.get("medium"),
        "color": None,
        "banner": None,
        "description": None,
        "episodes": node.get("num_episodes") or None,
        "episode_duration": round(duration / 60) if duration else None,
        "format": FORMATS.get(node.get("media_type") or ""),
        "airing_status": STATUSES.get(node.get("status") or ""),
        "season": (start.get("season") or "").upper() or None,
        "season_year": start.get("year"),
        "genres": [g["name"] for g in node.get("genres") or []],
        "tags": [],
        "studios": [s["name"] for s in node.get("studios") or []],
        "average_score": None,
        "popularity": node.get("num_list_users"),
        "next_airing": None,
        "mal_score": node.get("mean"),
        "rank": node.get("rank"),
    }


def matches(card: dict, *, season: str | None, year: int | None, formats: list[str] | None,
            status: str | None) -> bool:
    """Filters MAL's endpoint couldn't apply itself (e.g. a format while searching)."""
    return ((not season or card["season"] == season.upper()) and (not year or card["season_year"] == year)
            and (not formats or card["format"] in formats) and (not status or card["airing_status"] == status))


async def browse(session: AsyncSession, *, q: str | None = None, season: str | None = None, year: int | None = None,
                 formats: list[str] | None = None, status: str | None = None, sort: str | None = None,
                 page: int = 1, per_page: int = 30) -> tuple[list[dict], bool]:
    """Cards for a page of MAL results with our filters applied as far as MAL allows."""
    formats = [f for f in formats or [] if f in anilist.FORMATS]
    q = (q or "").strip() or None
    if q and len(q) < 3:  # MAL rejects shorter searches
        return [], False
    ranking = "bypopularity" if sort == "popularity" else "all"
    if not q and not (season and year):
        if status in RANKING_BY_STATUS:
            ranking, status = RANKING_BY_STATUS[status], None
        elif len(formats) == 1 and formats[0] in RANKING_BY_FORMAT:
            ranking, formats = RANKING_BY_FORMAT[formats[0]], []
    season_sort = "anime_score" if sort == "score" else "anime_num_list_users"
    nodes, has_next = await fetch_page(q=q, season=season if year else None, year=year if season else None,
                                       ranking=ranking, season_sort=season_sort, page=page, per_page=per_page)
    ids = await anilist_ids(session, [n["id"] for n in nodes])
    cards = [to_card(n, ids[n["id"]]) for n in nodes if n["id"] in ids]
    cards = [c for c in cards if matches(c, season=season, year=year, formats=formats, status=status)]
    seen: set[int] = set()  # two MAL entries can map to one AniList entry
    return [c for c in cards if not (c["id"] in seen or seen.add(c["id"]))], has_next
