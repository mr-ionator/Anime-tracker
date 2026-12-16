from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, utcnow
from app.models import User, UserSession
from app.services.crypto import hash_token

SESSION_COOKIE = "at_session"

DB = Annotated[AsyncSession, Depends(get_session)]


async def current_user(session: DB, at_session: Annotated[str | None, Cookie()] = None) -> User:
    if not at_session:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    row = await session.scalar(select(UserSession).where(UserSession.token_hash == hash_token(at_session)))
    if row is None or row.expires_at < utcnow():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    user = await session.get(User, row.user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def optional_user(session: DB, at_session: Annotated[str | None, Cookie()] = None) -> User | None:
    try:
        return await current_user(session, at_session)
    except HTTPException:
        return None


OptionalUser = Annotated[User | None, Depends(optional_user)]
