from datetime import timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from sqlalchemy import delete, func, select

from app.api.deps import DB, CurrentUser
from app.config import get_settings
from app.db import utcnow
from app.models import Anime, Integration, OAuthState, PushQueue, StremioItem, User
from app.schemas import MatchIn, StremioConnect, anime_to_dict
from app.services import anilist, mal
from app.services.crypto import encrypt, new_token
from app.services.list_sync import clear_queue_for, import_anilist, import_mal
from app.services.progress import log_event
from app.services.stremio import StremioAuthError, StremioClient, StremioError
from app.services.stremio_sync import resolve_manually, sync_user
from app.worker import run_in_background

router = APIRouter(prefix="/api", tags=["integrations"])
ANILIST_AUTH = "https://anilist.co/api/v2/oauth/authorize"
ANILIST_TOKEN = "https://anilist.co/api/v2/oauth/token"


async def _get(session: DB, user_id: int, provider: str) -> Integration | None:
    return await session.scalar(
        select(Integration).where(Integration.user_id == user_id, Integration.provider == provider)
    )


async def _upsert(session: DB, user_id: int, provider: str, **fields) -> Integration:
    integ = await _get(session, user_id, provider)
    if integ is None:
        integ = Integration(user_id=user_id, provider=provider, **fields)
        session.add(integ)
    else:
        for k, v in fields.items():
            setattr(integ, k, v)
    integ.enabled = True
    integ.last_error = None
    await session.flush()
    return integ


@router.get("/integrations")
async def list_integrations(user: CurrentUser, session: DB):
    s = get_settings()
    rows = {i.provider: i for i in (await session.scalars(select(Integration).where(Integration.user_id == user.id))).all()}
    pending = dict(
        (await session.execute(
            select(PushQueue.provider, func.count()).where(PushQueue.user_id == user.id).group_by(PushQueue.provider)
        )).all()
    )
    unmatched = await session.scalar(
        select(func.count()).select_from(StremioItem).where(
            StremioItem.user_id == user.id, StremioItem.match_status == "unmatched"
        )
    )
    configured = {"stremio": True, "anilist": bool(s.anilist_client_id), "mal": bool(s.mal_client_id)}
    out = []
    for provider in ("stremio", "anilist", "mal"):
        i = rows.get(provider)
        out.append({
            "provider": provider,
            "configured": configured[provider],
            "connected": bool(i and i.enabled),
            "username": i.external_username if i else None,
            "last_sync_at": i.last_sync_at.isoformat() if i and i.last_sync_at else None,
            "last_error": i.last_error if i else None,
            "pending_pushes": pending.get(provider, 0),
            "unmatched": unmatched if provider == "stremio" else None,
        })
    return out


@router.delete("/integrations/{provider}", status_code=204)
async def disconnect(provider: str, user: CurrentUser, session: DB):
    integ = await _get(session, user.id, provider)
    if integ:
        await session.delete(integ)
        await clear_queue_for(session, user.id, provider)
        await log_event(session, user.id, "disconnected", provider, f"Disconnected {provider}")
        await session.commit()


# ---------------------------------------------------------------- Stremio


@router.put("/integrations/stremio")
async def connect_stremio(body: StremioConnect, user: CurrentUser, session: DB):
    client = StremioClient(body.auth_key)
    try:
        info = await client.get_user()
    except StremioAuthError as exc:
        raise HTTPException(400, "Stremio didn't accept that auth key. Copy it again from Stremio Web.") from exc
    except (StremioError, httpx.HTTPError) as exc:
        raise HTTPException(502, f"Couldn't reach Stremio: {exc}") from exc
    await _upsert(session, user.id, "stremio", encrypted_token=encrypt(client.auth_key),
                  external_user_id=str(info.get("_id") or ""), external_username=info.get("email"),
                  last_sync_at=None)
    await log_event(session, user.id, "connected", "stremio", f"Connected Stremio ({info.get('email', 'account')})")
    await session.commit()
    run_in_background("stremio-initial-sync", _sync_job, user.id)
    return {"connected": True, "username": info.get("email")}


async def _sync_job(session, user_id: int):
    await sync_user(session, user_id)


@router.post("/integrations/stremio/sync")
async def sync_now(user: CurrentUser, session: DB):
    summary = await sync_user(session, user.id)
    if summary.error:
        raise HTTPException(400, summary.error)
    return summary.as_dict()


@router.get("/stremio/items")
async def stremio_items(user: CurrentUser, session: DB, status: str = "unmatched"):
    items = (
        await session.scalars(
            select(StremioItem)
            .where(StremioItem.user_id == user.id, StremioItem.match_status == status)
            .order_by(StremioItem.last_watched_at.desc().nulls_last())
            .limit(300)
        )
    ).all()
    ids = [i.matched_anime_id for i in items if i.matched_anime_id]
    animes = {a.id: a for a in (await session.scalars(select(Anime).where(Anime.id.in_(ids)))).all()} if ids else {}
    return [
        {
            "id": i.id,
            "stremio_id": i.stremio_id,
            "name": i.name,
            "type": i.type,
            "poster": i.poster,
            "season": i.last_season,
            "episode": i.last_episode,
            "last_watched_at": i.last_watched_at.isoformat() if i.last_watched_at else None,
            "match_status": i.match_status,
            "anime": anime_to_dict(animes.get(i.matched_anime_id)) if i.matched_anime_id in animes else None,
        }
        for i in items
    ]


async def _get_item(session: DB, user_id: int, item_id: int) -> StremioItem:
    item = await session.get(StremioItem, item_id)
    if item is None or item.user_id != user_id:
        raise HTTPException(404, "Item not found")
    return item


@router.post("/stremio/items/{item_id}/match")
async def match_item(item_id: int, body: MatchIn, user: CurrentUser, session: DB):
    item = await _get_item(session, user.id, item_id)
    catalog = await anilist.ensure_anime(session, [body.anime_id])
    if body.anime_id not in catalog:
        raise HTTPException(404, "Anime not found")
    await resolve_manually(session, user, item, body.anime_id, body.episode_offset)
    await log_event(session, user.id, "matched", "stremio", f"Linked “{item.name}” to {anime_to_dict(catalog[body.anime_id])['title']}",
                    body.anime_id)
    await session.commit()
    return {"ok": True}


@router.post("/stremio/items/{item_id}/ignore")
async def ignore_item(item_id: int, user: CurrentUser, session: DB, ignored: bool = True):
    item = await _get_item(session, user.id, item_id)
    item.match_status = "ignored" if ignored else "unmatched"
    await session.commit()
    return {"ok": True}


# ---------------------------------------------------------------- AniList / MAL OAuth


async def _new_state(session: DB, user_id: int, provider: str, verifier: str | None = None) -> str:
    await session.execute(delete(OAuthState).where(OAuthState.created_at < utcnow() - timedelta(hours=1)))
    state = new_token(24)
    session.add(OAuthState(state=state, user_id=user_id, provider=provider, code_verifier=verifier))
    await session.commit()
    return state


async def _consume_state(session: DB, state: str, provider: str, user_id: int) -> OAuthState:
    row = await session.get(OAuthState, state)
    expired = row is not None and row.created_at < utcnow() - timedelta(hours=1)
    # The signed-in user must be the one who started the flow, so nobody can be tricked into
    # linking their AniList/MAL account to someone else's tracker.
    if row is None or expired or row.provider != provider or row.user_id != user_id:
        raise HTTPException(400, "OAuth state expired — try connecting again")
    await session.delete(row)
    return row


def _back_to_app(provider: str, error: str | None = None) -> RedirectResponse:
    params = {"connected": provider} if not error else {"error": error, "provider": provider}
    return RedirectResponse(f"{get_settings().frontend_url}/integrations?{urlencode(params)}")


@router.get("/integrations/anilist/connect")
async def anilist_connect(user: CurrentUser, session: DB):
    s = get_settings()
    if not s.anilist_client_id:
        raise HTTPException(400, "AniList is not configured on this server (ANILIST_CLIENT_ID)")
    state = await _new_state(session, user.id, "anilist")
    params = {"client_id": s.anilist_client_id, "redirect_uri": s.anilist_redirect_uri,
              "response_type": "code", "state": state}
    return {"url": f"{ANILIST_AUTH}?{urlencode(params)}"}


@router.get("/integrations/anilist/callback")
async def anilist_callback(
    user: CurrentUser, session: DB, code: str | None = None, state: str | None = None, error: str | None = None
):
    if error or not code or not state:
        return _back_to_app("anilist", error or "cancelled")
    row = await _consume_state(session, state, "anilist", user.id)
    s = get_settings()
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(ANILIST_TOKEN, json={
            "grant_type": "authorization_code", "client_id": s.anilist_client_id,
            "client_secret": s.anilist_client_secret, "redirect_uri": s.anilist_redirect_uri, "code": code,
        }, headers={"Accept": "application/json"})
    if resp.status_code >= 400:
        return _back_to_app("anilist", "token_exchange_failed")
    data = resp.json()
    token = data["access_token"]
    try:
        viewer = await anilist.viewer(token)
    except anilist.AniListError:
        return _back_to_app("anilist", "viewer_failed")
    expires = utcnow() + timedelta(seconds=int(data.get("expires_in", 31536000)))
    await _upsert(session, row.user_id, "anilist", encrypted_token=encrypt(token), encrypted_refresh=None,
                  expires_at=expires, external_user_id=str(viewer["id"]), external_username=viewer["name"],
                  last_sync_at=None)
    await log_event(session, row.user_id, "connected", "anilist", f"Connected AniList ({viewer['name']})")
    await session.commit()
    run_in_background("import-anilist", _import_job, row.user_id, "anilist")
    return _back_to_app("anilist")


@router.get("/integrations/mal/connect")
async def mal_connect(user: CurrentUser, session: DB):
    if not get_settings().mal_client_id:
        raise HTTPException(400, "MyAnimeList is not configured on this server (MAL_CLIENT_ID)")
    verifier = new_token(64)[:128]
    state = await _new_state(session, user.id, "mal", verifier)
    return {"url": mal.authorize_url(state, verifier)}


@router.get("/integrations/mal/callback")
async def mal_callback(
    user: CurrentUser, session: DB, code: str | None = None, state: str | None = None, error: str | None = None
):
    if error or not code or not state:
        return _back_to_app("mal", error or "cancelled")
    row = await _consume_state(session, state, "mal", user.id)
    try:
        data = await mal.exchange_code(code, row.code_verifier or "")
        profile = await mal.me(data["access_token"])
    except mal.MALError:
        return _back_to_app("mal", "token_exchange_failed")
    await _upsert(session, row.user_id, "mal", encrypted_token=encrypt(data["access_token"]),
                  encrypted_refresh=encrypt(data["refresh_token"]) if data.get("refresh_token") else None,
                  expires_at=data["expires_at"], external_user_id=str(profile.get("id")),
                  external_username=profile.get("name"), last_sync_at=None)
    await log_event(session, row.user_id, "connected", "mal", f"Connected MyAnimeList ({profile.get('name')})")
    await session.commit()
    run_in_background("import-mal", _import_job, row.user_id, "mal")
    return _back_to_app("mal")


@router.post("/integrations/{provider}/import", status_code=202)
async def import_list(provider: str, user: CurrentUser, session: DB):
    if provider not in ("anilist", "mal"):
        raise HTTPException(404, "Unknown provider")
    integ = await _get(session, user.id, provider)
    if integ is None:
        raise HTTPException(400, f"Connect {provider} first")
    run_in_background(f"import-{provider}", _import_job, user.id, provider)
    return {"started": True}


async def _import_job(session, user_id: int, provider: str):
    user = await session.get(User, user_id)
    integ = await _get(session, user_id, provider)
    if user is None or integ is None:
        return
    try:
        if provider == "anilist":
            await import_anilist(session, user, integ)
        else:
            await import_mal(session, user, integ)
    except Exception as exc:  # noqa: BLE001
        await session.rollback()
        await log_event(session, user_id, "error", provider, f"Import failed: {exc}"[:500])
        failed = await _get(session, user_id, provider)
        if failed is not None:
            failed.last_error = "Import failed. Press “Import list” to retry; updates are paused until it works."
        await session.commit()
        raise
