"""Sign-in beyond email and password: Google, the hand-back to the Android app, and password reset.

AniList and MyAnimeList allow one redirect URL per app, so their sign-in callbacks share the URL used for
linking an account and live in `integrations.py`.
"""

import hashlib
import hmac
from datetime import timedelta
from html import escape
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import delete, func, select

from app.api.deps import DB, SESSION_COOKIE, CurrentUser
from app.api.ratelimit import limit
from app.config import get_settings
from app.db import utcnow
from app.models import AuthToken, OAuthState, User, UserSession
from app.schemas import DeleteAccountIn, ForgotIn, ResetIn, user_to_dict
from app.services import accounts, email, mal, oauth
from app.services.crypto import hash_password, hash_token, new_token
from app.worker import run_in_background

router = APIRouter(prefix="/api/auth", tags=["auth"])

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
ANILIST_AUTH = "https://anilist.co/api/v2/oauth/authorize"
# The Android app registers this scheme to receive the result of a browser sign-in.
APP_SCHEME = "io.github.mrionator.animetracker"
BROWSER_COOKIE = "at_oauth"
PROVIDER_NAMES = {"google": "Google", "anilist": "AniList", "mal": "MyAnimeList"}


def configured(provider: str) -> bool:
    s = get_settings()
    return bool({"google": s.google_client_id and s.google_client_secret,
                 "anilist": s.anilist_client_id and s.anilist_client_secret,
                 "mal": s.mal_client_id}[provider])


@router.get("/options")
async def options():
    """What the sign-in screen should offer."""
    s = get_settings()
    development = s.environment != "production"
    return {
        **{p: configured(p) for p in PROVIDER_NAMES},
        "password_reset": bool(s.smtp_host) or development,
        "development": development,
        "support_email": s.support_email,
    }


# ---------------------------------------------------------------- finishing a browser sign-in


def _to_android(params: dict) -> HTMLResponse:
    url = escape(f"{APP_SCHEME}://auth?{urlencode(params)}")
    return HTMLResponse(f"""<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="0;url={url}">
<title>Return to Anime Tracker</title>
<body style="font-family:sans-serif;background:#0b0b12;color:#f4f4f5;text-align:center;padding:3em 1em">
<p><a style="color:#c4b5fd;font-size:1.2em" href="{url}">Return to Anime Tracker</a></p>""")


def login_error(message: str, app: bool) -> Response:
    if app:
        return _to_android({"error": message})
    return RedirectResponse(f"{get_settings().frontend_url}/login?{urlencode({'error': message})}")


def same_browser(request: Request, row: OAuthState) -> bool:
    """The callback must arrive in the browser that started, so nobody can be signed in to another's account."""
    cookie = request.cookies.get(BROWSER_COOKIE, "")
    return bool(row.browser_hash) and hmac.compare_digest(hash_token(cookie), row.browser_hash)


async def finish_sign_in(session: DB, row: OAuthState, user: User, is_new: bool) -> Response:
    if row.app_challenge:
        # The browser can't share its cookie with the app, so hand over a short-lived ticket that only
        # the app instance holding the matching verifier can redeem.
        ticket = new_token()
        session.add(AuthToken(user_id=user.id, purpose="app_new" if is_new else "app", token_hash=hash_token(ticket),
                              challenge=row.app_challenge, expires_at=utcnow() + timedelta(minutes=2)))
        await session.commit()
        return _to_android({"ticket": ticket})
    path = "/integrations?welcome=1" if is_new else "/"
    response = RedirectResponse(f"{get_settings().frontend_url}{path}")
    await accounts.start_session(session, response, user)
    response.delete_cookie(BROWSER_COOKIE, path="/api")
    return response


@router.get("/oauth/{provider}/start", dependencies=[limit("oauth", 30)])
async def oauth_start(provider: str, session: DB,
                      app_challenge: str | None = Query(default=None, pattern="^[0-9a-f]{64}$")):
    if provider not in PROVIDER_NAMES:
        raise HTTPException(404, "Unknown provider")
    if not configured(provider):
        return login_error(f"{PROVIDER_NAMES[provider]} sign-in isn't set up on this server yet.", bool(app_challenge))
    s = get_settings()
    browser = new_token(24)
    verifier = new_token(64)[:128] if provider == "mal" else None
    state = await oauth.new_state(session, None, provider, verifier,
                                  app_challenge=app_challenge, browser_hash=hash_token(browser))
    if provider == "mal":
        url = mal.authorize_url(state, verifier)
    elif provider == "anilist":
        url = f"{ANILIST_AUTH}?" + urlencode({"client_id": s.anilist_client_id, "redirect_uri": s.anilist_redirect_uri,
                                              "response_type": "code", "state": state})
    else:
        url = f"{GOOGLE_AUTH}?" + urlencode({"client_id": s.google_client_id, "redirect_uri": s.google_redirect_uri,
                                             "response_type": "code", "scope": "openid email profile",
                                             "state": state, "prompt": "select_account"})
    response = RedirectResponse(url)
    response.set_cookie(BROWSER_COOKIE, browser, max_age=600, httponly=True, secure=s.cookie_secure,
                        samesite="lax", path="/api")
    return response


@router.get("/google/callback")
async def google_callback(request: Request, session: DB, code: str | None = None, state: str | None = None,
                          error: str | None = None):
    row = await session.get(OAuthState, state) if state else None
    if row is None or row.provider != "google" or oauth.is_expired(row) or not same_browser(request, row):
        return login_error("That sign-in attempt expired. Please try again.", False)
    await session.delete(row)
    await session.commit()
    app = bool(row.app_challenge)
    if error or not code:
        return login_error("Google sign-in was cancelled.", app)

    s = get_settings()
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(GOOGLE_TOKEN, data={
            "grant_type": "authorization_code", "code": code, "client_id": s.google_client_id,
            "client_secret": s.google_client_secret, "redirect_uri": s.google_redirect_uri,
        })
        if resp.status_code >= 400:
            return login_error("Google sign-in failed. Please try again.", app)
        info = await client.get(GOOGLE_USERINFO, headers={"Authorization": f"Bearer {resp.json()['access_token']}"})
    profile = info.json() if info.status_code < 400 else {}
    sub, address = str(profile.get("sub") or ""), str(profile.get("email") or "").lower()
    if not sub or not address or not profile.get("email_verified"):
        return login_error("Google didn't share a verified email address.", app)

    user = await accounts.find_by_identity(session, "google", sub)
    is_new = False
    if user is None:
        user = await session.scalar(select(User).where(User.email == address))
        if user is None:
            user = await accounts.create_user(session, email=address, display_name=profile.get("name"),
                                              email_verified=True)
            is_new = True
        elif not user.email_verified:
            # Someone may have registered this address without owning it, so don't merge silently.
            return login_error("An account with this email already exists. Sign in with your password, or use "
                               "“Forgot password” once and Google sign-in will work from then on.", app)
        await accounts.link_identity(session, user.id, "google", sub)
    return await finish_sign_in(session, row, user, is_new)


@router.get("/app-login")
async def app_login(session: DB, ticket: str, verifier: str):
    """Opened inside the Android app's web view to turn a browser sign-in into a session there."""
    row = await session.scalar(select(AuthToken).where(
        AuthToken.token_hash == hash_token(ticket), AuthToken.purpose.in_(("app", "app_new"))))
    challenge = hashlib.sha256(verifier.encode()).hexdigest()
    if row is None or row.expires_at < utcnow() or not hmac.compare_digest(challenge, row.challenge or ""):
        return RedirectResponse(f"/login?{urlencode({'error': 'That sign-in attempt expired. Please try again.'})}")
    user = await session.get(User, row.user_id)
    path = "/integrations?welcome=1" if row.purpose == "app_new" else "/"
    await session.delete(row)
    response = RedirectResponse(path)
    await accounts.start_session(session, response, user)
    return response


# ---------------------------------------------------------------- password reset


@router.post("/forgot", status_code=202, dependencies=[limit("forgot", 5)])
async def forgot_password(body: ForgotIn, session: DB):
    """Always answers the same way, so it can't be used to discover who has an account."""
    user = await session.scalar(select(User).where(User.email == body.email.lower()))
    if user is not None:
        await session.execute(delete(AuthToken).where(AuthToken.expires_at < utcnow()))
        outstanding = await session.scalar(select(func.count()).select_from(AuthToken).where(
            AuthToken.user_id == user.id, AuthToken.purpose == "reset"))
        if outstanding < 3:
            token = new_token()
            session.add(AuthToken(user_id=user.id, purpose="reset", token_hash=hash_token(token),
                                  expires_at=utcnow() + timedelta(hours=1)))
            await session.commit()
            link = f"{get_settings().frontend_url}/reset-password?token={token}"
            run_in_background("reset-email", _send_reset, user.email, link)
    return {"ok": True}


async def _send_reset(_session, address: str, link: str) -> None:
    await email.send(address, "Reset your Anime Tracker password",
                     f"Open this link to choose a new password. It works once and expires in an hour.\n\n{link}\n\n"
                     "If you didn't ask for this, you can ignore this email.")


@router.post("/reset", dependencies=[limit("reset", 10)])
async def reset_password(body: ResetIn, session: DB, response: Response):
    row = await session.scalar(select(AuthToken).where(
        AuthToken.token_hash == hash_token(body.token), AuthToken.purpose == "reset"))
    if row is None or row.expires_at < utcnow():
        raise HTTPException(400, "This reset link has expired. Request a new one.")
    user = await session.get(User, row.user_id)
    user.password_hash = hash_password(body.password)
    user.email_verified = True  # they received the email
    await session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    await session.execute(delete(AuthToken).where(AuthToken.user_id == user.id))
    await accounts.start_session(session, response, user)
    return user_to_dict(user)


# ---------------------------------------------------------------- account deletion


@router.post("/delete-account", status_code=204)
async def delete_account(body: DeleteAccountIn, user: CurrentUser, session: DB, response: Response):
    await accounts.delete_user(session, user.id)
    response.delete_cookie(SESSION_COOKIE, path="/")
