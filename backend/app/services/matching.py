"""Map Stremio ids (kitsu / imdb / mal / anilist) to AniList catalog ids."""

import logging
from dataclasses import dataclass

import httpx
from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import IdMap, StremioOverride
from app.services import anilist
from app.services.stremio import ParsedVideo, parse_video_id

log = logging.getLogger(__name__)


@dataclass
class Match:
    status: str  # matched | unmatched | not_anime | unplayed (in the library, never played, can't tell yet)
    anime_id: int | None = None
    episode_offset: int = 0


async def resolve(session: AsyncSession, user_id: int, item_id: str, parsed: ParsedVideo) -> Match:
    # 1. User overrides win.
    season_key = parsed.season if parsed.season is not None else -1
    override = await session.scalar(
        select(StremioOverride)
        .where(
            StremioOverride.user_id == user_id,
            StremioOverride.stremio_id == item_id,
            StremioOverride.season.in_((season_key, -1)),
        )
        .order_by(StremioOverride.season.desc())
    )
    if override:
        return Match("matched", override.anime_id, override.episode_offset)

    if parsed.provider == "anilist":
        return Match("matched", int(parsed.base_id))

    if parsed.provider == "kitsu":
        anilist_id = await session.scalar(
            select(IdMap.anilist_id).where(IdMap.kitsu_id == int(parsed.base_id), IdMap.anilist_id.is_not(None))
        )
        return Match("matched", anilist_id) if anilist_id else Match("unmatched")

    if parsed.provider == "mal":
        mal_id = int(parsed.base_id)
        anilist_id = await session.scalar(
            select(IdMap.anilist_id).where(IdMap.mal_id == mal_id, IdMap.anilist_id.is_not(None))
        )
        if not anilist_id:
            try:
                medias = await anilist.fetch_media_by_mal_ids([mal_id])
                anilist_id = medias[0]["id"] if medias else None
            except Exception as exc:  # noqa: BLE001 - network issues shouldn't break sync
                log.warning("MAL→AniList lookup failed: %s", exc)
        return Match("matched", anilist_id) if anilist_id else Match("unmatched")

    if parsed.provider in ("imdb", "tmdb"):
        rows = await show_rows(session, parsed)
        if not rows:
            return Match("not_anime")  # a regular TV show or movie: not tracked
        return await pick_imdb(session, rows, parsed)

    return Match("unmatched")


SERIES_FORMATS = {"TV", "TV_SHORT", "ONA"}
_ROW = (IdMap.anilist_id, IdMap.tvdb_season, IdMap.type, IdMap.episode_offset)


async def show_rows(session: AsyncSession, parsed: ParsedVideo) -> list:
    """Id-map rows for an IMDb or TMDB show/movie. Seasons are TVDB-style (TMDB's are the same for anime)."""
    has = IdMap.anilist_id.is_not(None)
    if parsed.provider == "imdb":
        return (await session.execute(select(*_ROW).where(IdMap.imdb_id == parsed.base_id, has))).all()
    tmdb = int(parsed.base_id)
    if parsed.season is None:  # a movie, or a show Stremio listed without an episode
        movies = (await session.execute(select(*_ROW).where(IdMap.tmdb_movie_id == tmdb, has))).all()
        if movies:
            return movies
    return (await session.execute(select(*_ROW).where(IdMap.tmdb_tv_id == tmdb, has))).all()


async def known_anime(session: AsyncSession, item_id: str) -> Match:
    """Sort a Stremio library item that hasn't been played yet: anime we know, not anime, or can't tell.

    Nothing is asked of the user until something is actually played ("unplayed" stays out of Needs matching).
    """
    parsed = parse_video_id(item_id, None)
    if parsed.provider in ("imdb", "tmdb"):
        rows = await show_rows(session, parsed)
        if not rows:
            return Match("not_anime")
        return Match("matched", rows[0].anilist_id) if len(rows) == 1 else Match("unplayed")
    if parsed.provider in ("kitsu", "mal", "anilist"):
        found = await resolve(session, 0, item_id, parsed)
        return found if found.status == "matched" else Match("unplayed")
    return Match("unplayed")


async def pick_imdb(session: AsyncSession, rows, parsed: ParsedVideo) -> Match:
    """IMDb/TVDB show + season + episode -> the AniList entry, splitting seasons that AniList has in parts.

    Stremio's built-in catalog (Cinemeta) numbers episodes like TVDB: Attack on Titan "Season 3" runs 1-22,
    while AniList has "Season 3" (12 episodes) and "Season 3 Part 2" (10). Episode 13 is Part 2's episode 1.
    """
    match = _pick_imdb(rows, parsed)
    if match.status == "matched" or parsed.season is None:
        return match
    parts = [r for r in rows if r.tvdb_season == parsed.season and (r.type or "").upper() in SERIES_FORMATS]
    if len(parts) < 2:
        return match
    starts = sorted(((getattr(r, "episode_offset", None) or 0), r.anilist_id) for r in parts)
    if len({o for o, _ in starts}) == len(starts):  # the id map says where each part starts
        before, anilist_id = starts[0]
        for offset, aid in starts:
            if offset < parsed.episode:
                before, anilist_id = offset, aid
        return Match("matched", anilist_id, before)
    try:
        animes = await anilist.ensure_anime(session, [r.anilist_id for r in parts])
    except anilist.AniListError as exc:
        log.warning("Couldn't load the parts of %s season %s: %s", parsed.base_id, parsed.season, exc)
        return match
    if len(animes) < len(parts):
        return match
    ordered = sorted(animes.values(), key=_start_key)
    before = 0
    for i, anime in enumerate(ordered):
        last = i == len(ordered) - 1
        if not anime.episodes and not last:
            return match  # an earlier part with no episode count: can't tell where the next one starts
        if last or parsed.episode <= before + anime.episodes:
            return Match("matched", anime.id, before)
        before += anime.episodes
    return match


def _start_key(anime) -> tuple:
    d = anime.start_date or {}
    return (d.get("year") or 9999, d.get("month") or 12, d.get("day") or 31, anime.id)


def _pick_imdb(rows, parsed: ParsedVideo) -> Match:
    if parsed.season is None:  # movie
        movies = [r for r in rows if (r.type or "").upper() == "MOVIE"]
        pool = movies or rows
        return Match("matched", pool[0].anilist_id) if len(pool) == 1 else Match("unmatched")
    same_season = [r for r in rows if r.tvdb_season == parsed.season]
    if len(same_season) == 1:
        return Match("matched", same_season[0].anilist_id)
    if len(rows) == 1 and rows[0].tvdb_season in (None, parsed.season) and parsed.season == 1:
        return Match("matched", rows[0].anilist_id)
    # Split cours / absolute numbering / ambiguous → ask the user once.
    return Match("unmatched")


# ---------------------------------------------------------------- id map loading


def _int(v) -> int | None:
    try:
        return int(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _season_field(value, key: str) -> int | None:
    return _int(value.get(key)) if isinstance(value, dict) else _int(value)


def parse_id_map(entries: list[dict]) -> list[dict]:
    rows = []
    for e in entries:
        imdb = e.get("imdb_id")
        if isinstance(imdb, list):
            imdb = imdb[0] if imdb else None
        season = e.get("season")
        tmdb = e.get("themoviedb_id") if isinstance(e.get("themoviedb_id"), dict) else {}
        movie = tmdb.get("movie")
        if isinstance(movie, list):
            movie = movie[0] if movie else None
        row = {
            "anilist_id": _int(e.get("anilist_id")),
            "mal_id": _int(e.get("mal_id")),
            "kitsu_id": _int(e.get("kitsu_id")),
            "imdb_id": imdb if isinstance(imdb, str) and imdb.startswith("tt") else None,
            "tvdb_id": _int(e.get("thetvdb_id") or e.get("tvdb_id")),
            "tvdb_season": _season_field(season, "tvdb"),
            "episode_offset": _season_field(e.get("episode_offset"), "tvdb"),
            "tmdb_tv_id": _int(tmdb.get("tv")),
            "tmdb_movie_id": _int(movie),
            "tmdb_season": _season_field(season, "tmdb") if isinstance(season, dict) else None,
            "type": (e.get("type") or None),
        }
        if row["anilist_id"] or row["mal_id"]:
            rows.append(row)
    return rows


async def refresh_id_map(session: AsyncSession) -> int:
    url = get_settings().id_map_url
    async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        entries = resp.json()
    rows = parse_id_map(entries)
    await session.execute(delete(IdMap))
    for i in range(0, len(rows), 2000):
        await session.execute(insert(IdMap), rows[i : i + 2000])
    await session.commit()
    log.info("Loaded %d id-map rows", len(rows))
    return len(rows)


async def id_map_count(session: AsyncSession) -> int:
    return await session.scalar(select(func.count()).select_from(IdMap)) or 0
