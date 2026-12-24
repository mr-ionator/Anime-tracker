"""The personal Stremio addon: library lists as Stremio catalogs, episode lists, and the playback signal.

Protocol: https://github.com/Stremio/stremio-addon-sdk/blob/master/docs/protocol.md
Every user gets a link with a secret in it, so each request is tied to one account.
"""

import html
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, quote

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy import select

from app.api.deps import DB, CurrentUser
from app.config import get_settings
from app.db import utcnow
from app.models import AddonKey, Anime, IdMap, NowPlaying, User, UserAnime
from app.schemas import anime_to_dict
from app.services import anilist, matching, now_playing
from app.services.cache import cached
from app.services.crypto import decrypt, encrypt, hash_token, new_token
from app.services.progress import display_title
from app.services.stremio import parse_video_id

log = logging.getLogger(__name__)
addon = APIRouter(prefix="/stremio/{token}", tags=["stremio addon"], include_in_schema=False)
api = APIRouter(prefix="/api", tags=["stremio addon"])

ADDON_ID = "io.github.mrionator.animetracker"
CATALOGS = [("watching", "Watching"), ("plan_to_watch", "Plan to Watch"), ("on_hold", "On Hold"),
            ("completed", "Completed"), ("dropped", "Dropped")]
PAGE = 100


def _json(data: dict, max_age: int = 0) -> JSONResponse:
    # Stremio Web calls addons from the browser, so they must allow any origin.
    return JSONResponse(data, headers={"Access-Control-Allow-Origin": "*",
                                       "Cache-Control": f"max-age={max_age}" if max_age else "no-store"})


async def _user(session: DB, token: str) -> User:
    key = await session.scalar(select(AddonKey).where(AddonKey.token_hash == hash_token(token)))
    if key is None:
        raise HTTPException(404, "Unknown addon link. Install the addon again from Anime Tracker.")
    now = utcnow()
    if key.last_used_at is None or now - key.last_used_at > timedelta(minutes=10):
        key.last_used_at = now
        await session.commit()
    return await session.get(User, key.user_id)


def manifest() -> dict:
    s = get_settings()
    return {
        "id": ADDON_ID,
        "version": "1.0.0",
        "name": "Anime Tracker",
        "description": "Your Anime Tracker lists in Stremio. Episodes you play are tracked live and "
                       "update your progress, AniList and MyAnimeList.",
        "logo": f"{s.api_url}/icon-256.png",
        "resources": [
            "catalog",
            {"name": "meta", "types": ["anime"], "idPrefixes": ["kitsu:"]},
            {"name": "subtitles", "types": ["anime", "series", "movie"], "idPrefixes": ["kitsu:", "tt"]},
        ],
        "types": ["anime", "series", "movie"],
        "idPrefixes": ["kitsu:", "tt"],
        "catalogs": [{"type": "anime", "id": f"at-{key}", "name": name, "extra": [{"name": "skip"}]}
                     for key, name in CATALOGS],
        "behaviorHints": {"configurable": False},
    }


@addon.get("/manifest.json")
async def addon_manifest(token: str, session: DB):
    await _user(session, token)
    return _json(manifest())


# ---------------------------------------------------------------- catalogs


@dataclass
class Card:
    type: str  # anime | series | movie
    id: str
    season: int | None = None  # the Stremio season, for IMDb series
    offset: int = 0  # Stremio episode = AniList episode + offset (seasons AniList splits into parts)


async def stremio_ids(session: DB, animes: list[Anime], prefer: str = "stremio") -> dict[int, Card]:
    """AniList id -> how to show it in Stremio.

    "stremio" (the default, like Nami Catalogs' "IMDb>Kitsu"): use the IMDb id whenever the entry maps to a
    real season, so the card opens Stremio's own page (Cinemeta), works with every stream addon and shows
    up in Stremio's Continue Watching. Kitsu ids (one page per AniList entry) fill the gaps: specials, OVAs,
    and shows IMDb doesn't split the way AniList does. "kitsu" always prefers Kitsu.
    """
    ids = [a.id for a in animes]
    rows = (await session.execute(select(IdMap.anilist_id, IdMap.kitsu_id, IdMap.imdb_id, IdMap.tvdb_season).where(
        IdMap.anilist_id.in_(ids)))).all()
    kitsu = {a: k for a, k, _, _ in rows if k}
    imdb = {a: (i, season) for a, _, i, season in rows if i}
    offsets = await _part_offsets(session, {imdb[a.id] for a in animes if a.id in imdb})
    out = {}
    for a in animes:
        fmt = (a.format or "").upper()
        tt, season = imdb.get(a.id, (None, None))
        if tt and fmt == "MOVIE":
            imdb_card = Card("movie", tt)
        elif tt and season and season >= 1 and fmt in matching.SERIES_FORMATS:
            imdb_card = Card("series", tt, season, offsets.get(a.id, 0))
        else:
            imdb_card = None
        kitsu_card = Card("anime", f"kitsu:{kitsu[a.id]}") if a.id in kitsu else None
        loose = Card("series", tt) if tt else None  # the whole show, when that's all we know
        order = (kitsu_card, imdb_card) if prefer == "kitsu" else (imdb_card, kitsu_card)
        card = order[0] or order[1] or loose
        if card:
            out[a.id] = card
    return out


async def _part_offsets(session: DB, seasons: set[tuple[str, int | None]]) -> dict[int, int]:
    """Episodes that come before each part of a season AniList splits (Attack on Titan S3 Part 2 -> 12)."""
    seasons = {(tt, s) for tt, s in seasons if s}
    if not seasons:
        return {}
    rows = (await session.execute(select(IdMap.anilist_id, IdMap.imdb_id, IdMap.tvdb_season, IdMap.type).where(
        IdMap.imdb_id.in_({tt for tt, _ in seasons}), IdMap.anilist_id.is_not(None)))).all()
    groups: dict[tuple[str, int], list[int]] = {}
    for r in rows:
        if (r.imdb_id, r.tvdb_season) in seasons and (r.type or "").upper() in matching.SERIES_FORMATS:
            groups.setdefault((r.imdb_id, r.tvdb_season), []).append(r.anilist_id)
    split = [ids for ids in groups.values() if len(ids) > 1]
    if not split:
        return {}
    known = {a.id: a for a in (await session.scalars(select(Anime).where(
        Anime.id.in_([i for ids in split for i in ids])))).all()}
    out = {}
    for ids in split:
        before = 0
        for anime in sorted((known[i] for i in ids if i in known), key=matching._start_key):
            out[anime.id] = before
            before += anime.episodes or 0
    return out


def describe(entry: UserAnime, card: Card | None = None) -> str:
    a = entry.anime
    total = f" of {a.episodes}" if a.episodes else ""
    if entry.status == "watching":
        nxt = entry.progress + 1
        where = f"S{card.season} E{nxt + card.offset}" if card and card.season else f"episode {nxt}"
        text = f"Watched {entry.progress}{total}. Next: {where}."
    elif entry.status == "completed":
        text = "Completed" + (f" · your score {entry.score:g}/10" if entry.score is not None else "") + "."
    elif entry.progress:
        text = f"Stopped at episode {entry.progress}{total}."
    else:
        text = f"{a.episodes} episodes." if a.episodes else ""
    if card and card.season and card.type == "series":
        text = f"{display_title(a)} (season {card.season} in Stremio). {text}"
    return f"{text}\n\n{_plain(a.description)}".strip()


def _plain(text: str | None) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", text or "")).strip()


@addon.get("/catalog/{kind}/{catalog_id}.json")
@addon.get("/catalog/{kind}/{catalog_id}/{extra}.json")
async def addon_catalog(token: str, kind: str, catalog_id: str, session: DB, extra: str = ""):
    user = await _user(session, token)
    status = catalog_id.removeprefix("at-")
    if status not in dict(CATALOGS):
        return _json({"metas": []})
    skip = int((parse_qs(extra).get("skip") or ["0"])[0] or 0)
    query = select(UserAnime).where(UserAnime.user_id == user.id, UserAnime.status == status)
    if status == "watching":
        query = query.order_by(UserAnime.last_watched_at.desc().nulls_last(), UserAnime.updated_at.desc())
    else:
        query = query.order_by(UserAnime.updated_at.desc())
    entries = (await session.scalars(query.offset(skip).limit(PAGE))).unique().all()
    ids = await stremio_ids(session, [e.anime for e in entries], user.setting("stremio_pages"))
    metas, seen = [], set()
    for e in entries:
        card = ids.get(e.anime_id)
        if card is None or card.id in seen:
            continue  # no Kitsu or IMDb id (Stremio couldn't find streams), or another season of a show listed
        seen.add(card.id)
        a = e.anime
        metas.append({
            "id": card.id, "type": card.type, "name": display_title(a), "poster": a.poster, "posterShape": "poster",
            "background": a.banner, "genres": a.genres, "description": describe(e, card),
            "releaseInfo": str(a.season_year) if a.season_year else None,
        })
    return _json({"metas": metas})


# ---------------------------------------------------------------- episode lists


@addon.get("/meta/{kind}/{meta_id}.json")
async def addon_meta(token: str, kind: str, meta_id: str, session: DB):
    await _user(session, token)
    if not re.fullmatch(r"kitsu:\d+", meta_id):
        return _json({"meta": None})

    async def from_kitsu_addon():
        url = f"{get_settings().kitsu_addon_url}/meta/anime/{meta_id}.json"
        async with httpx.AsyncClient(timeout=10, headers={"User-Agent": "AnimeTracker-StremioAddon/1.0"}) as client:
            resp = await client.get(url)
        resp.raise_for_status()
        return resp.json()

    try:
        data = await cached(session, f"addon:meta:{meta_id}", 12 * 3600, from_kitsu_addon)
        if data.get("meta"):
            return _json(data, max_age=3600)
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("Anime Kitsu addon unavailable for %s: %s", meta_id, exc)
    meta = await own_meta(session, meta_id)
    return _json({"meta": meta}, max_age=600)


async def own_meta(session: DB, meta_id: str) -> dict | None:
    """A basic episode list from our catalog, for when the Anime Kitsu addon can't be reached."""
    anilist_id = await session.scalar(select(IdMap.anilist_id).where(
        IdMap.kitsu_id == int(meta_id.split(":")[1]), IdMap.anilist_id.is_not(None)))
    if anilist_id is None:
        return None
    try:
        a = (await anilist.ensure_anime(session, [anilist_id])).get(anilist_id)
    except anilist.AniListError:
        a = await session.get(Anime, anilist_id)
    if a is None:
        return None
    count = a.episodes
    if a.airing_status == "RELEASING" and a.next_airing:
        count = int(a.next_airing.get("episode", 1)) - 1
    start = a.start_date or {}
    first = datetime(start.get("year") or 2000, start.get("month") or 1, start.get("day") or 1, tzinfo=timezone.utc)
    return {
        "id": meta_id, "type": "series", "name": display_title(a), "poster": a.poster, "background": a.banner,
        "description": _plain(a.description), "genres": a.genres,
        "videos": [{"id": f"{meta_id}:{n}", "title": f"Episode {n}", "season": 1, "episode": n,
                    "released": (first + timedelta(weeks=n - 1)).isoformat()} for n in range(1, (count or 1) + 1)],
    }


# ---------------------------------------------------------------- playback signal


@addon.get("/subtitles/{kind}/{video_id}.json")
@addon.get("/subtitles/{kind}/{video_id}/{extra}.json")
async def addon_subtitles(token: str, kind: str, video_id: str, session: DB, extra: str = ""):
    """Stremio asks subtitle addons for every video it starts playing: that's our "now watching" signal."""
    user = await _user(session, token)
    try:
        await _record_start(session, user, video_id)
    except Exception:  # noqa: BLE001 - never get in the way of playback
        await session.rollback()
        log.exception("Could not record playback of %s", video_id)
    return _json({"subtitles": []})


async def _record_start(session: DB, user: User, video_id: str) -> None:
    item_id = video_id.split(":")[0] if video_id.startswith("tt") else ":".join(video_id.split(":")[:2])
    parsed = parse_video_id(item_id, video_id)
    match = await matching.resolve(session, user.id, item_id, parsed)
    episode = parsed.episode - match.episode_offset
    if match.status != "matched" or match.anime_id is None or episode < 1:
        return
    anime = (await anilist.ensure_anime(session, [match.anime_id])).get(match.anime_id)
    if anime is None:
        return
    await now_playing.started(session, user.id, anime, episode, video_id)
    await session.commit()


# ---------------------------------------------------------------- for the app


def _links(token: str) -> dict:
    url = f"{get_settings().api_url}/stremio/{token}/manifest.json"
    return {
        "manifest_url": url,
        "install_url": "stremio://" + url.split("://", 1)[1],
        "web_install_url": f"https://web.stremio.com/#/addons?addon={quote(url, safe='')}",
    }


@api.get("/integrations/stremio/addon")
async def addon_status(user: CurrentUser, session: DB):
    key = await session.get(AddonKey, user.id)
    if key is None:
        return {"installed": False}
    return {"installed": True, "last_used_at": key.last_used_at, **_links(decrypt(key.encrypted_token))}


@api.post("/integrations/stremio/addon")
async def addon_create(user: CurrentUser, session: DB, renew: bool = False):
    """Your addon link. `renew` makes a new one and stops the old link working."""
    key = await session.get(AddonKey, user.id)
    if key is not None and not renew:
        return await addon_status(user, session)
    token = new_token(24)
    if key is None:
        key = AddonKey(user_id=user.id)
        session.add(key)
    key.token_hash, key.encrypted_token, key.last_used_at = hash_token(token), encrypt(token), None
    await session.commit()
    return await addon_status(user, session)


@api.delete("/integrations/stremio/addon", status_code=204)
async def addon_delete(user: CurrentUser, session: DB):
    if key := await session.get(AddonKey, user.id):
        await session.delete(key)
        await session.commit()


@api.get("/now-playing")
async def get_now_playing(user: CurrentUser, session: DB):
    np = await session.get(NowPlaying, user.id)
    anime = await session.get(Anime, np.anime_id) if np else None
    now = utcnow()
    if np is None or anime is None:
        return None
    duration = now_playing.duration_of(np, anime)
    if not now_playing.is_active(np, duration, now):
        return None
    remaining, kind = now_playing.remaining_episodes(anime, np.episode)
    return {
        "anime": anime_to_dict(anime),
        "episode": np.episode,
        "position_s": np.position_s,
        "position_at": np.position_at,
        "duration_s": duration,
        "episode_duration_s": (anime.episode_duration * 60) if anime.episode_duration else duration,
        "paused": np.paused,
        "remaining_episodes": remaining,
        "remaining_kind": kind,
        "server_time": now,
    }
