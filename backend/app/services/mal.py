"""MyAnimeList API v2 client (OAuth2 + PKCE)."""

from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import httpx

from app.config import get_settings

AUTH_URL = "https://myanimelist.net/v1/oauth2/authorize"
TOKEN_URL = "https://myanimelist.net/v1/oauth2/token"
API = "https://api.myanimelist.net/v2"

STATUS_TO_MAL = {
    "watching": "watching",
    "completed": "completed",
    "plan_to_watch": "plan_to_watch",
    "on_hold": "on_hold",
    "dropped": "dropped",
}
MAL_TO_STATUS = {v: k for k, v in STATUS_TO_MAL.items()}


class MALError(Exception):
    pass


class MALAuthError(MALError):
    pass


def authorize_url(state: str, code_verifier: str) -> str:
    s = get_settings()
    params = {
        "response_type": "code",
        "client_id": s.mal_client_id,
        "state": state,
        "redirect_uri": s.mal_redirect_uri,
        # MAL only supports the "plain" PKCE method.
        "code_challenge": code_verifier,
        "code_challenge_method": "plain",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


def _token_expiry(data: dict) -> datetime:
    return datetime.now(timezone.utc) + timedelta(seconds=int(data.get("expires_in", 3600)) - 60)


async def _token_request(form: dict) -> dict:
    s = get_settings()
    form = {"client_id": s.mal_client_id, **form}
    if s.mal_client_secret:  # some MAL app types have no secret
        form["client_secret"] = s.mal_client_secret
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(TOKEN_URL, data=form)
    if resp.status_code >= 400:
        raise MALAuthError(f"MAL token request failed ({resp.status_code}): {resp.text[:200]}")
    data = resp.json()
    data["expires_at"] = _token_expiry(data)
    return data


async def exchange_code(code: str, code_verifier: str) -> dict:
    return await _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": code_verifier,
            "redirect_uri": get_settings().mal_redirect_uri,
        }
    )


async def refresh(refresh_token: str) -> dict:
    return await _token_request({"grant_type": "refresh_token", "refresh_token": refresh_token})


async def _request(method: str, path: str, token: str, **kwargs) -> httpx.Response:
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.request(method, f"{API}{path}", headers={"Authorization": f"Bearer {token}"}, **kwargs)
    if resp.status_code == 401:
        raise MALAuthError("MAL token expired or revoked")
    return resp


async def me(token: str) -> dict:
    resp = await _request("GET", "/users/@me", token)
    if resp.status_code >= 400:
        raise MALError(f"MAL /users/@me failed: {resp.status_code}")
    return resp.json()


async def update_status(token: str, mal_id: int, status: str, progress: int, score: float | None) -> None:
    form: dict = {"status": STATUS_TO_MAL[status], "num_watched_episodes": progress}
    if score is not None:
        form["score"] = max(0, min(10, round(score)))
    resp = await _request("PATCH", f"/anime/{mal_id}/my_list_status", token, data=form)
    if resp.status_code >= 400:
        raise MALError(f"MAL update failed ({resp.status_code}): {resp.text[:200]}")


async def delete_status(token: str, mal_id: int) -> None:
    resp = await _request("DELETE", f"/anime/{mal_id}/my_list_status", token)
    if resp.status_code not in (200, 404):
        raise MALError(f"MAL delete failed ({resp.status_code})")


async def fetch_user_list(token: str) -> list[dict]:
    """All entries of the user's anime list: [{"node": {...}, "list_status": {...}}]."""
    entries: list[dict] = []
    # start_date / finish_date are only returned when requested by name.
    fields = "list_status{status,score,num_episodes_watched,updated_at,start_date,finish_date}"
    url: str | None = f"{API}/users/@me/animelist?fields={fields}&limit=1000&nsfw=true"
    async with httpx.AsyncClient(timeout=30) as client:
        while url:
            resp = await client.get(url, headers={"Authorization": f"Bearer {token}"})
            if resp.status_code == 401:
                raise MALAuthError("MAL token expired or revoked")
            if resp.status_code >= 400:
                raise MALError(f"MAL list fetch failed: {resp.status_code}")
            body = resp.json()
            entries.extend(body.get("data") or [])
            url = (body.get("paging") or {}).get("next")
    return entries
