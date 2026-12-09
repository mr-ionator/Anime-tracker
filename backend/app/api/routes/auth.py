from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status
from sqlalchemy import delete, select

from app.api.deps import DB, SESSION_COOKIE, CurrentUser
from app.config import get_settings
from app.db import utcnow
from app.models import User, UserList, UserSession
from app.models.user import DEFAULT_USER_SETTINGS
from app.schemas import LoginIn, MeUpdate, SignupIn, user_to_dict
from app.services.crypto import hash_password, hash_token, new_token, verify_password
from app.services.stats import get_tz

router = APIRouter(prefix="/api/auth", tags=["auth"])

STARTER_LISTS = [("Favorites", "#f43f5e"), ("Comfort watches", "#f59e0b"), ("Rewatch", "#10b981")]


async def _start_session(session: DB, response: Response, user: User) -> None:
    s = get_settings()
    token = new_token()
    session.add(UserSession(token_hash=hash_token(token), user_id=user.id,
                            expires_at=utcnow() + timedelta(days=s.session_days)))
    await session.commit()
    response.set_cookie(
        SESSION_COOKIE, token, max_age=s.session_days * 86400, httponly=True,
        secure=s.cookie_secure, samesite="lax", path="/",
    )


@router.post("/signup", status_code=201)
async def signup(body: SignupIn, session: DB, response: Response):
    email = body.email.lower()
    if await session.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    tz = body.timezone if body.timezone and get_tz(body.timezone).key == body.timezone else "UTC"
    user = User(email=email, password_hash=hash_password(body.password), display_name=body.display_name,
                timezone=tz, settings=dict(DEFAULT_USER_SETTINGS))
    session.add(user)
    await session.flush()
    for i, (name, color) in enumerate(STARTER_LISTS):
        session.add(UserList(user_id=user.id, name=name, color=color, position=i))
    await _start_session(session, response, user)
    return user_to_dict(user)


@router.post("/login")
async def login(body: LoginIn, session: DB, response: Response):
    user = await session.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(user.password_hash, body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    await _start_session(session, response, user)
    return user_to_dict(user)


@router.post("/logout", status_code=204)
async def logout(session: DB, response: Response, at_session: Annotated[str | None, Cookie()] = None):
    if at_session:
        await session.execute(delete(UserSession).where(UserSession.token_hash == hash_token(at_session)))
        await session.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me")
async def me(user: CurrentUser):
    return user_to_dict(user)


@router.patch("/me")
async def update_me(body: MeUpdate, user: CurrentUser, session: DB):
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.timezone:
        if get_tz(body.timezone).key != body.timezone:
            raise HTTPException(422, "Unknown timezone")
        user.timezone = body.timezone
    if body.settings is not None:
        allowed = {k: v for k, v in body.settings.items() if k in DEFAULT_USER_SETTINGS}
        user.settings = {**(user.settings or {}), **allowed}
    session.add(user)
    await session.commit()
    return user_to_dict(user)
