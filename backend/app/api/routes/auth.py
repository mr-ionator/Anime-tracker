from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Response, status
from sqlalchemy import delete, select

from app.api.deps import DB, SESSION_COOKIE, CurrentUser
from app.api.ratelimit import limit
from app.models import User, UserSession
from app.models.user import DEFAULT_USER_SETTINGS
from app.schemas import LoginIn, MeUpdate, SignupIn, user_to_dict
from app.services.accounts import create_user, start_session
from app.services.crypto import hash_password, hash_token, verify_password
from app.services.stats import get_tz

router = APIRouter(prefix="/api/auth", tags=["auth"])

@router.post("/signup", status_code=201, dependencies=[limit("signup", 10)])
async def signup(body: SignupIn, session: DB, response: Response):
    email = body.email.lower()
    if await session.scalar(select(User).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    tz = body.timezone if body.timezone and get_tz(body.timezone).key == body.timezone else "UTC"
    user = await create_user(session, email=email, password_hash=hash_password(body.password),
                             display_name=body.display_name, timezone=tz)
    await start_session(session, response, user)
    return user_to_dict(user)


@router.post("/login", dependencies=[limit("login", 10)])
async def login(body: LoginIn, session: DB, response: Response):
    user = await session.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(user.password_hash, body.password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    await start_session(session, response, user)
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
