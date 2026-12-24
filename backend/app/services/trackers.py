"""Trakt and Simkl as tracking sources.

Many players already report what you watch to Trakt or Simkl (Kodi addons, Plex, Jellyfin, Infuse,
Stremio's own Trakt option, Simkl's browser extension for Netflix/Crunchyroll...). Reading those
accounts brings all of that in without supporting each player separately.

- Trakt: episode history (with the time of each watch) and what's playing right now.
- Simkl: per-anime watched-episode counts. Simkl has no "playing now".

Both are read only: nothing is written back to them.
"""

import base64
import hashlib
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db import utcnow
from app.models import IdMap, Integration, NowPlaying, User
from app.services import anilist, matching, now_playing
from app.services.crypto import decrypt, encrypt
from app.services.matching import Match
from app.services.progress import log_event
from app.services.stremio import ParsedVideo, parse_stremio_time

log = logging.getLogger(__name__)
USER_AGENT = "AnimeTracker/1.0"
NAMES = {"trakt": "Trakt", "simkl": "Simkl"}

TRAKT_AUTH = "https://trakt.tv/oauth/authorize"
TRAKT_API = "https://api.trakt.tv"
SIMKL_AUTH = "https://simkl.com/oauth2/authorize"
SIMKL_API = "https://api.simkl.com"
SIMKL_ISSUER = "https://simkl.com"
MAX_HISTORY_PAGES = 30  # first import: the newest 3,000 plays


class TrackerError(Exception):
    pass


class TrackerAuthError(TrackerError):
    """The account's access was revoked; the user has to connect again."""


def configured(provider: str) -> bool:
    s = get_settings()
    return bool({"trakt": s.trakt_client_id and s.trakt_client_secret,
                 "simkl": s.simkl_client_id and s.simkl_client_secret}[provider])


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def authorize_url(provider: str, state: str, verifier: str | None) -> str:
    s = get_settings()
    redirect = s.tracker_redirect_uri(provider)
    if provider == "trakt":
        return f"{TRAKT_AUTH}?" + urlencode({"response_type": "code", "client_id": s.trakt_client_id,
                                            "redirect_uri": redirect, "state": state})
    return f"{SIMKL_AUTH}?" + urlencode({
        "response_type": "code", "client_id": s.simkl_client_id, "redirect_uri": redirect, "scope": "media:read",
        "state": state, "code_challenge": pkce_challenge(verifier or ""), "code_challenge_method": "S256",
    })


# ---------------------------------------------------------------- tokens


async def _token_request(provider: str, form: dict) -> dict:
    s = get_settings()
    async with httpx.AsyncClient(timeout=20, headers={"User-Agent": USER_AGENT}) as client:
        if provider == "trakt":
            resp = await client.post(f"{TRAKT_API}/oauth/token", json={
                **form, "client_id": s.trakt_client_id, "client_secret": s.trakt_client_secret,
                "redirect_uri": s.tracker_redirect_uri("trakt")})
        else:
            resp = await client.post(f"{SIMKL_API}/oauth2/token", data={**form, "client_id": s.simkl_client_id},
                                     auth=(s.simkl_client_id, s.simkl_client_secret))
    if resp.status_code in (400, 401):
        raise TrackerAuthError(f"{NAMES[provider]} refused the sign-in ({resp.status_code})")
    if resp.status_code >= 400:
        raise TrackerError(f"{NAMES[provider]} token request failed ({resp.status_code})")
    return resp.json()


async def exchange_code(provider: str, code: str, verifier: str | None) -> dict:
    form = {"grant_type": "authorization_code", "code": code}
    if provider == "simkl":
        form |= {"redirect_uri": get_settings().tracker_redirect_uri("simkl"), "code_verifier": verifier or ""}
    return await _token_request(provider, form)


def token_fields(data: dict) -> dict:
    return {
        "encrypted_token": encrypt(data["access_token"]),
        "encrypted_refresh": encrypt(data["refresh_token"]) if data.get("refresh_token") else None,
        "expires_at": utcnow() + timedelta(seconds=int(data.get("expires_in") or 86400) - 120),
    }


async def access_token(session: AsyncSession, integ: Integration) -> str:
    """The stored token, refreshed first when it's about to expire."""
    if integ.expires_at and integ.expires_at < utcnow() + timedelta(minutes=5) and integ.encrypted_refresh:
        data = await _token_request(integ.provider, {"grant_type": "refresh_token",
                                                     "refresh_token": decrypt(integ.encrypted_refresh)})
        for key, value in token_fields(data).items():
            setattr(integ, key, value)
        await session.commit()
    return decrypt(integ.encrypted_token)


# ---------------------------------------------------------------- API calls


async def call(provider: str, token: str, method: str, path: str, params: dict | None = None) -> httpx.Response:
    s = get_settings()
    headers = {"User-Agent": USER_AGENT, "Authorization": f"Bearer {token}"}
    params = dict(params or {})
    if provider == "trakt":
        headers |= {"trakt-api-version": "2", "trakt-api-key": s.trakt_client_id, "Content-Type": "application/json"}
        url = f"{TRAKT_API}{path}"
    else:
        params |= {"client_id": s.simkl_client_id, "app-name": "anime-tracker", "app-version": "1.0"}
        url = f"{SIMKL_API}{path}"
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.request(method, url, headers=headers, params=params)
    if resp.status_code == 401:
        raise TrackerAuthError(f"{NAMES[provider]} access was revoked. Connect it again.")
    if resp.status_code >= 400:
        raise TrackerError(f"{NAMES[provider]} returned {resp.status_code} for {path}")
    return resp


async def account(provider: str, token: str) -> tuple[str | None, str | None]:
    """(account id, display name)."""
    try:
        if provider == "trakt":
            me = (await call("trakt", token, "GET", "/users/me")).json()
            return (me.get("ids") or {}).get("slug"), me.get("username")
        data = (await call("simkl", token, "POST", "/users/settings")).json()
        return str((data.get("account") or {}).get("id") or "") or None, (data.get("user") or {}).get("name")
    except TrackerError:
        log.warning("Could not read the %s account name", provider)
        return None, None


# ---------------------------------------------------------------- matching to the catalog


async def match_show(session: AsyncSession, user_id: int, ids: dict, season: int | None, episode: int) -> Match:
    """A Trakt show/movie (IMDb or TVDB ids, TVDB-style seasons) -> AniList entry."""
    imdb = ids.get("imdb")
    if imdb:
        found = await matching.resolve(session, user_id, imdb, ParsedVideo("imdb", imdb, season, episode))
        if found.status != "not_anime":
            return found
    tvdb = ids.get("tvdb")
    if tvdb:
        rows = (await session.execute(select(IdMap.anilist_id, IdMap.tvdb_season, IdMap.type).where(
            IdMap.tvdb_id == int(tvdb), IdMap.anilist_id.is_not(None)))).all()
        if rows:
            return await matching.pick_imdb(session, rows, ParsedVideo("tvdb", str(tvdb), season, episode))
    return Match("not_anime")


async def match_anime_ids(session: AsyncSession, ids: dict) -> int | None:
    """Simkl anime ids (AniList, MAL, Kitsu) -> AniList id."""
    if ids.get("anilist"):
        return int(ids["anilist"])
    for column, key in ((IdMap.mal_id, "mal"), (IdMap.kitsu_id, "kitsu")):
        if ids.get(key) and str(ids[key]).isdigit():
            found = await session.scalar(select(IdMap.anilist_id).where(
                column == int(ids[key]), IdMap.anilist_id.is_not(None)))
            if found:
                return found
    return None


# ---------------------------------------------------------------- syncing


@dataclass
class TrackerSummary:
    updated: int = 0
    error: str | None = None


async def sync(session: AsyncSession, user_id: int, provider: str) -> TrackerSummary:
    summary = TrackerSummary()
    integ = await session.scalar(select(Integration).where(
        Integration.user_id == user_id, Integration.provider == provider))
    user = await session.get(User, user_id)
    if integ is None or user is None or not integ.enabled:
        summary.error = f"{NAMES[provider]} is not connected"
        return summary
    integ_id = integ.id
    try:
        token = await access_token(session, integ)
        state = dict(integ.sync_state or {})
        if provider == "trakt":
            await _trakt(session, user, token, state, summary)
        else:
            await _simkl(session, user, token, state, summary)
    except (TrackerError, httpx.HTTPError, ValueError) as exc:
        await session.rollback()
        integ = await session.get(Integration, integ_id)
        integ.last_error = str(exc)[:500] or f"{NAMES[provider]} sync failed"
        integ.last_sync_at = utcnow()
        await session.commit()
        summary.error = integ.last_error
        return summary
    integ.sync_state = state
    integ.last_sync_at = utcnow()
    integ.last_error = None
    await session.commit()
    return summary


async def _apply(session: AsyncSession, user: User, anime_id: int, episode: int, watched_at, summary) -> None:
    from app.services.stremio_sync import apply_watch  # shares the Stremio rules (never decreases, etc.)

    # first_seen=True logs just this episode: Trakt reports each play separately.
    await apply_watch(session, user, anime_id, episode, True, first_seen=True, watched_at=watched_at,
                      duration_ms=None)
    summary.updated += 1


async def _trakt(session: AsyncSession, user: User, token: str, state: dict, summary: TrackerSummary) -> None:
    await _trakt_watching(session, user, token)
    activity = (await call("trakt", token, "GET", "/sync/last_activities")).json()
    marker = {"episodes": (activity.get("episodes") or {}).get("watched_at"),
              "movies": (activity.get("movies") or {}).get("watched_at")}
    for kind in ("episodes", "movies"):
        if not marker[kind] or marker[kind] == state.get(kind):
            continue  # never watched anything of this kind, or nothing new
        plays: list[dict] = []
        params = {"limit": 100}
        if state.get(f"{kind}_since"):
            params["start_at"] = state[f"{kind}_since"]
        for page in range(1, MAX_HISTORY_PAGES + 1):
            resp = await call("trakt", token, "GET", f"/sync/history/{kind}", {**params, "page": page})
            plays.extend(resp.json())
            if page >= int(resp.headers.get("X-Pagination-Page-Count", 1)):
                break
        for play in sorted(plays, key=lambda p: p.get("watched_at") or ""):
            watched_at = parse_stremio_time(play.get("watched_at"))
            if kind == "episodes":
                ep = play.get("episode") or {}
                match = await match_show(session, user.id, (play.get("show") or {}).get("ids") or {},
                                         ep.get("season"), int(ep.get("number") or 0))
                episode = int(ep.get("number") or 0) - match.episode_offset
            else:
                match = await match_show(session, user.id, (play.get("movie") or {}).get("ids") or {}, None, 1)
                episode = 1
            if match.status == "matched" and match.anime_id and episode >= 1:
                await _apply(session, user, match.anime_id, episode, watched_at, summary)
        if plays:
            state[f"{kind}_since"] = max(p["watched_at"] for p in plays if p.get("watched_at"))
        state[kind] = marker[kind]


async def _trakt_watching(session: AsyncSession, user: User, token: str) -> None:
    """Trakt knows what's playing in apps that report live (it gives start and expected end, not position)."""
    resp = await call("trakt", token, "GET", "/users/me/watching")
    np = await session.get(NowPlaying, user.id)
    if resp.status_code == 204 or not resp.content:
        if np is not None and np.source == "trakt":
            await session.delete(np)
        return
    data = resp.json()
    if data.get("type") == "episode":
        ep = data.get("episode") or {}
        match = await match_show(session, user.id, (data.get("show") or {}).get("ids") or {},
                                 ep.get("season"), int(ep.get("number") or 0))
        episode = int(ep.get("number") or 0) - match.episode_offset
    else:
        match = await match_show(session, user.id, (data.get("movie") or {}).get("ids") or {}, None, 1)
        episode = 1
    started, ends = parse_stremio_time(data.get("started_at")), parse_stremio_time(data.get("expires_at"))
    if match.status != "matched" or not match.anime_id or episode < 1 or not started or not ends:
        return
    if np is not None and np.source == "addon" and np.anime_id == match.anime_id and np.episode == episode:
        return  # the Stremio addon already tracks this one, with real positions
    await anilist.ensure_anime(session, [match.anime_id])
    await now_playing.live(session, user.id, match.anime_id, episode, f"trakt:{match.anime_id}:{episode}",
                           started, ends, source="trakt")


async def _simkl(session: AsyncSession, user: User, token: str, state: dict, summary: TrackerSummary) -> None:
    from app.services.stremio_sync import apply_watch

    activity = (await call("simkl", token, "GET", "/sync/activities")).json()
    marker = (activity.get("anime") or {}).get("all")
    if not marker or marker == state.get("anime"):
        return
    params = {"extended": "full"}
    if state.get("anime"):
        params["date_from"] = state["anime"]
    data = (await call("simkl", token, "GET", "/sync/all-items/anime/all", params)).json() or {}
    items = data.get("anime") or []
    first_import = not state.get("anime")
    for item in sorted(items, key=lambda i: i.get("last_watched_at") or ""):
        show = item.get("show") or item.get("anime") or {}
        count = int(item.get("watched_episodes_count") or 0)
        if count < 1:
            continue
        anime_id = await match_anime_ids(session, show.get("ids") or {})
        if anime_id is None:
            continue
        await apply_watch(session, user, anime_id, count, True, first_seen=first_import,
                          watched_at=parse_stremio_time(item.get("last_watched_at")), duration_ms=None)
        summary.updated += 1
        ids = show.get("ids") or {}
        if ids.get("simkl") and not first_import:
            # Simkl asks apps to credit them, with a link to the title on Simkl.
            await log_event(session, user.id, "sync", "simkl",
                            f"Simkl: {show.get('title') or 'an anime'} is at episode {count}", anime_id,
                            data={"url": f"https://simkl.com/anime/{ids['simkl']}/{ids.get('slug') or ''}".rstrip("/")})
    state["anime"] = marker
