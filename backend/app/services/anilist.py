"""AniList GraphQL client: catalog metadata, explore queries, relations, and user-list writes."""

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import utcnow
from app.models import Anime, AnimeRelation

log = logging.getLogger(__name__)

MEDIA_FIELDS = """
fragment M on Media {
  id idMal
  title { romaji english native }
  coverImage { large extraLarge color }
  bannerImage
  description(asHtml: false)
  episodes duration format status season seasonYear
  genres
  tags { name rank isMediaSpoiler }
  averageScore popularity
  studios(isMain: true) { nodes { name } }
  nextAiringEpisode { episode airingAt }
  startDate { year month day }
}
"""

FORMATS = ["TV", "TV_SHORT", "MOVIE", "SPECIAL", "OVA", "ONA", "MUSIC"]
AIRING_STATUSES = ["RELEASING", "FINISHED", "NOT_YET_RELEASED", "CANCELLED", "HIATUS"]
SEASONS = ["WINTER", "SPRING", "SUMMER", "FALL"]
SORTS = {
    "popularity": "POPULARITY_DESC",
    "score": "SCORE_DESC",
    "trending": "TRENDING_DESC",
    "newest": "START_DATE_DESC",
    "title": "TITLE_ROMAJI",
    "relevance": "SEARCH_MATCH",
}


class AniListError(Exception):
    pass


class AniListAuthError(AniListError):
    """The user's access token was rejected; they need to reconnect."""


class _RateLimiter:
    """Simple sliding-window limiter; AniList allows ~30-90 req/min depending on load."""

    def __init__(self, per_minute: int = 28):
        self.per_minute = per_minute
        self.calls: list[float] = []
        self.lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self.lock:
            while True:
                now = time.monotonic()
                self.calls = [t for t in self.calls if now - t < 60]
                if len(self.calls) < self.per_minute:
                    self.calls.append(now)
                    return
                await asyncio.sleep(60 - (now - self.calls[0]) + 0.05)


_limiter = _RateLimiter()


async def graphql(query: str, variables: dict | None = None, token: str | None = None, retries: int = 3) -> dict:
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = {"query": query, "variables": {k: v for k, v in (variables or {}).items() if v is not None}}
    for attempt in range(retries):
        await _limiter.acquire()
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(get_settings().anilist_graphql_url, json=payload, headers=headers)
        if resp.status_code == 429 and attempt < retries - 1:
            wait = int(resp.headers.get("Retry-After", "10"))
            log.warning("AniList rate limited; sleeping %ss", wait)
            await asyncio.sleep(min(wait, 65))
            continue
        try:
            body = resp.json()
        except ValueError as exc:
            raise AniListError(f"AniList returned HTTP {resp.status_code}") from exc
        if body.get("errors"):
            msg = "; ".join(e.get("message", "?") for e in body["errors"])
            if token and ("Invalid token" in msg or "Unauthorized" in msg):
                raise AniListAuthError(msg)
            raise AniListError(msg)
        return body.get("data") or {}
    raise AniListError("AniList rate limit exceeded")


# ---------------------------------------------------------------- catalog cache


def _media_to_fields(m: dict) -> dict[str, Any]:
    title = m.get("title") or {}
    cover = m.get("coverImage") or {}
    return {
        "mal_id": m.get("idMal"),
        "title_romaji": title.get("romaji"),
        "title_english": title.get("english"),
        "title_native": title.get("native"),
        "poster": cover.get("extraLarge") or cover.get("large"),
        "color": cover.get("color"),
        "banner": m.get("bannerImage"),
        "description": m.get("description"),
        "episodes": m.get("episodes"),
        "episode_duration": m.get("duration"),
        "format": m.get("format"),
        "airing_status": m.get("status"),
        "season": m.get("season"),
        "season_year": m.get("seasonYear"),
        "genres": m.get("genres") or [],
        "tags": [
            {"name": t["name"], "rank": t.get("rank") or 0}
            for t in (m.get("tags") or [])
            if not t.get("isMediaSpoiler")
        ][:20],
        "studios": [s["name"] for s in ((m.get("studios") or {}).get("nodes") or [])],
        "average_score": m.get("averageScore"),
        "popularity": m.get("popularity"),
        "next_airing": m.get("nextAiringEpisode"),
        "start_date": m.get("startDate"),
    }


async def upsert_media(session: AsyncSession, medias: list[dict]) -> dict[int, Anime]:
    """Insert or refresh catalog rows from AniList media objects."""
    out: dict[int, Anime] = {}
    # The same media can appear several times in one response (e.g. as a relation and a recommendation).
    medias = list({m["id"]: m for m in medias if m and m.get("id")}.values())
    if not medias:
        return out
    ids = [m["id"] for m in medias]
    existing = {a.id: a for a in (await session.scalars(select(Anime).where(Anime.id.in_(ids)))).all()}
    for m in medias:
        fields = _media_to_fields(m)
        anime = existing.get(m["id"])
        if anime is None:
            anime = Anime(id=m["id"], **fields)
            session.add(anime)
        else:
            for k, v in fields.items():
                setattr(anime, k, v)
        anime.fetched_at = utcnow()
        out[m["id"]] = anime
    await session.flush()
    return out


async def fetch_media_by_ids(ids: list[int]) -> list[dict]:
    query = MEDIA_FIELDS + """
    query ($ids: [Int], $page: Int) {
      Page(page: $page, perPage: 50) { media(id_in: $ids, type: ANIME) { ...M } }
    }"""
    out: list[dict] = []
    for i in range(0, len(ids), 50):
        chunk = ids[i : i + 50]
        data = await graphql(query, {"ids": chunk, "page": 1})
        out.extend(data["Page"]["media"])
    return out


async def fetch_media_by_mal_ids(mal_ids: list[int]) -> list[dict]:
    query = MEDIA_FIELDS + """
    query ($ids: [Int]) {
      Page(page: 1, perPage: 50) { media(idMal_in: $ids, type: ANIME) { ...M } }
    }"""
    out: list[dict] = []
    for i in range(0, len(mal_ids), 50):
        data = await graphql(query, {"ids": mal_ids[i : i + 50]})
        out.extend(data["Page"]["media"])
    return out


async def ensure_anime(session: AsyncSession, ids: list[int], max_age_days: int = 7) -> dict[int, Anime]:
    """Return catalog rows for the given AniList ids, fetching missing/stale ones."""
    ids = list(dict.fromkeys(i for i in ids if i))
    if not ids:
        return {}
    rows = {a.id: a for a in (await session.scalars(select(Anime).where(Anime.id.in_(ids)))).all()}
    now = utcnow()

    def stale(a: Anime) -> bool:
        age_days = (now - a.fetched_at).total_seconds() / 86400
        # Airing shows change often (episode counts, next airing); refresh daily.
        limit = 1 if a.airing_status in ("RELEASING", "NOT_YET_RELEASED") else max_age_days
        return age_days > limit

    to_fetch = [i for i in ids if i not in rows or stale(rows[i])]
    if to_fetch:
        try:
            medias = await fetch_media_by_ids(to_fetch)
            rows.update(await upsert_media(session, medias))
        except (AniListError, httpx.HTTPError) as exc:
            log.warning("AniList fetch failed for %s: %s", to_fetch[:5], exc)
    return rows


# ---------------------------------------------------------------- explore


def current_season(now: datetime | None = None) -> tuple[str, int]:
    """The anime season airing now. Seasons follow when shows premiere, not the weather:
    Winter = January-March, Spring = April-June, Summer = July-September, Fall = October-December.
    So December is still Fall of that year (AniList and MyAnimeList use the same quarters).
    """
    now = now or datetime.now(timezone.utc)
    return SEASONS[(now.month - 1) // 3], now.year


def next_season(now: datetime | None = None) -> tuple[str, int]:
    season, year = current_season(now)
    idx = SEASONS.index(season)
    return (SEASONS[(idx + 1) % 4], year + 1 if idx == 3 else year)


def user_now(tz_name: str | None) -> datetime:
    """Now, in the user's timezone, so the season changes at their midnight on 1 January, April, July, October."""
    try:
        return datetime.now(ZoneInfo(tz_name or "UTC"))
    except (ZoneInfoNotFoundError, ValueError):
        return datetime.now(timezone.utc)


EXPLORE_QUERY = MEDIA_FIELDS + """
query (
  $page: Int, $perPage: Int, $search: String, $genre_in: [String], $tag_in: [String],
  $season: MediaSeason, $seasonYear: Int, $format_in: [MediaFormat], $status: MediaStatus,
  $averageScore_greater: Int, $averageScore_lesser: Int, $episodes_greater: Int, $episodes_lesser: Int,
  $id_not_in: [Int], $sort: [MediaSort]
) {
  Page(page: $page, perPage: $perPage) {
    pageInfo { hasNextPage currentPage total }
    media(
      type: ANIME, isAdult: false, search: $search, genre_in: $genre_in, tag_in: $tag_in,
      season: $season, seasonYear: $seasonYear, format_in: $format_in, status: $status,
      averageScore_greater: $averageScore_greater, averageScore_lesser: $averageScore_lesser,
      episodes_greater: $episodes_greater, episodes_lesser: $episodes_lesser,
      id_not_in: $id_not_in, sort: $sort
    ) { ...M }
  }
}"""

STUDIO_QUERY = MEDIA_FIELDS + """
query ($studio: String, $page: Int, $perPage: Int, $sort: [MediaSort]) {
  Studio(search: $studio) {
    name
    media(page: $page, perPage: $perPage, sort: $sort, isMain: true) {
      pageInfo { hasNextPage currentPage total }
      nodes { ...M type isAdult }
    }
  }
}"""


def build_explore_variables(
    *,
    page: int = 1,
    per_page: int = 30,
    search: str | None = None,
    genres: list[str] | None = None,
    tags: list[str] | None = None,
    season: str | None = None,
    year: int | None = None,
    formats: list[str] | None = None,
    status: str | None = None,
    min_score: int | None = None,
    max_score: int | None = None,
    min_episodes: int | None = None,
    max_episodes: int | None = None,
    exclude_ids: list[int] | None = None,
    sort: str | None = None,
) -> dict[str, Any]:
    """Translate UI filters into AniList GraphQL variables. Pure function (unit tested)."""
    if sort not in SORTS:
        sort = "relevance" if search else "popularity"
    if sort == "relevance" and not search:
        sort = "popularity"
    sort_values = [SORTS[sort]]
    if sort == "relevance":
        sort_values.append("POPULARITY_DESC")
    v: dict[str, Any] = {
        "page": max(1, page),
        "perPage": max(1, min(per_page, 50)),
        "search": (search or "").strip() or None,
        "genre_in": genres or None,
        "tag_in": tags or None,
        "season": season.upper() if season and season.upper() in SEASONS else None,
        "seasonYear": year,
        "format_in": [f for f in (formats or []) if f in FORMATS] or None,
        "status": status if status in AIRING_STATUSES else None,
        # AniList's *_greater / *_lesser filters are exclusive; make the UI ranges inclusive.
        "averageScore_greater": min_score - 1 if min_score else None,
        "averageScore_lesser": max_score + 1 if max_score is not None and max_score < 100 else None,
        "episodes_greater": min_episodes - 1 if min_episodes else None,
        "episodes_lesser": max_episodes + 1 if max_episodes else None,
        "id_not_in": exclude_ids[:500] if exclude_ids else None,
        "sort": sort_values,
    }
    return {k: val for k, val in v.items() if val is not None}


async def explore(variables: dict[str, Any]) -> dict:
    data = await graphql(EXPLORE_QUERY, variables)
    page = data["Page"]
    return {"page_info": page["pageInfo"], "media": page["media"]}


async def explore_by_studio(studio: str, page: int, per_page: int, sort: str | None) -> dict:
    data = await graphql(
        STUDIO_QUERY, {"studio": studio, "page": page, "perPage": per_page, "sort": [SORTS.get(sort or "", "POPULARITY_DESC")]}
    )
    st = data.get("Studio")
    if not st:
        return {"page_info": {"hasNextPage": False, "currentPage": 1, "total": 0}, "media": []}
    nodes = [n for n in st["media"]["nodes"] if n.get("type") == "ANIME" and not n.get("isAdult")]
    return {"page_info": st["media"]["pageInfo"], "media": nodes}


async def filter_options() -> dict:
    data = await graphql(
        """query { GenreCollection MediaTagCollection { name category isAdult } }"""
    )
    tags = [t for t in data["MediaTagCollection"] if not t.get("isAdult")]
    return {
        "genres": [g for g in data["GenreCollection"] if g != "Hentai"],
        "tags": [{"name": t["name"], "category": t["category"]} for t in tags],
        "formats": FORMATS,
        "statuses": AIRING_STATUSES,
        "seasons": SEASONS,
        "sorts": list(SORTS.keys()),
    }


# ---------------------------------------------------------------- relations & recommendations

RELATIONS_QUERY = MEDIA_FIELDS + """
query ($id: Int) {
  Media(id: $id, type: ANIME) {
    ...M
    relations { edges { relationType node { ...M type } } }
    recommendations(sort: RATING_DESC, perPage: 15) {
      nodes { rating mediaRecommendation { ...M type isAdult } }
    }
  }
}"""


async def refresh_relations(session: AsyncSession, anime_id: int) -> None:
    data = await graphql(RELATIONS_QUERY, {"id": anime_id})
    media = data.get("Media")
    if not media:
        return
    related: list[tuple[dict, str, int]] = []
    for edge in (media.get("relations") or {}).get("edges") or []:
        node = edge.get("node") or {}
        if node.get("type") == "ANIME":
            related.append((node, edge["relationType"], 0))
    for node in (media.get("recommendations") or {}).get("nodes") or []:
        rec = node.get("mediaRecommendation")
        if rec and rec.get("type") == "ANIME" and not rec.get("isAdult") and (node.get("rating") or 0) > 0:
            related.append((rec, "RECOMMENDATION", node["rating"]))

    rows = await upsert_media(session, [media] + [r[0] for r in related])
    await session.execute(delete(AnimeRelation).where(AnimeRelation.anime_id == anime_id))
    seen: set[tuple[int, str]] = set()
    for node, kind, rating in related:
        key = (node["id"], kind)
        if key in seen or node["id"] == anime_id:
            continue
        seen.add(key)
        session.add(AnimeRelation(anime_id=anime_id, related_id=node["id"], kind=kind, rating=rating))
    rows[anime_id].relations_fetched_at = utcnow()
    await session.flush()


# ---------------------------------------------------------------- user list (OAuth)

STATUS_TO_ANILIST = {
    "watching": "CURRENT",
    "completed": "COMPLETED",
    "plan_to_watch": "PLANNING",
    "on_hold": "PAUSED",
    "dropped": "DROPPED",
}
ANILIST_TO_STATUS = {v: k for k, v in STATUS_TO_ANILIST.items()} | {"REPEATING": "watching"}


async def viewer(token: str) -> dict:
    data = await graphql("query { Viewer { id name } }", token=token)
    return data["Viewer"]


async def save_entry(token: str, anime_id: int, status: str, progress: int, score: float | None) -> None:
    query = """
    mutation ($mediaId: Int, $status: MediaListStatus, $progress: Int, $scoreRaw: Int) {
      SaveMediaListEntry(mediaId: $mediaId, status: $status, progress: $progress, scoreRaw: $scoreRaw) { id }
    }"""
    await graphql(
        query,
        {
            "mediaId": anime_id,
            "status": STATUS_TO_ANILIST[status],
            "progress": progress,
            "scoreRaw": round(score * 10) if score is not None else None,
        },
        token=token,
    )


async def delete_entry(token: str, user_id: int, anime_id: int) -> None:
    try:
        data = await graphql(
            "query ($userId: Int, $mediaId: Int) { MediaList(userId: $userId, mediaId: $mediaId) { id } }",
            {"userId": user_id, "mediaId": anime_id},
            token=token,
        )
    except AniListError as exc:
        if "Not Found" in str(exc):
            return
        raise
    entry = data.get("MediaList")
    if entry:
        await graphql(
            "mutation ($id: Int) { DeleteMediaListEntry(id: $id) { deleted } }", {"id": entry["id"]}, token=token
        )


async def fetch_user_list(token: str, user_id: int) -> list[dict]:
    query = MEDIA_FIELDS + """
    query ($userId: Int) {
      MediaListCollection(userId: $userId, type: ANIME) {
        lists { entries {
          status progress score(format: POINT_10_DECIMAL) updatedAt
          startedAt { year month day } completedAt { year month day }
          media { ...M }
        } }
      }
    }"""
    data = await graphql(query, {"userId": user_id}, token=token)
    entries = []
    for lst in (data.get("MediaListCollection") or {}).get("lists") or []:
        entries.extend(lst.get("entries") or [])
    return entries
