"""Creating, signing in and deleting user accounts."""

from datetime import timedelta

from fastapi import Response
from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SESSION_COOKIE
from app.config import get_settings
from app.db import Base, utcnow
from app.models import Identity, ListItem, User, UserAnime, UserList, UserSession
from app.models.user import DEFAULT_USER_SETTINGS
from app.services.crypto import hash_token, new_token

STARTER_LISTS = [("Favorites", "#f43f5e"), ("Comfort watches", "#f59e0b"), ("Rewatch", "#10b981")]


async def create_user(session: AsyncSession, *, email: str | None = None, password_hash: str | None = None,
                      display_name: str | None = None, timezone: str = "UTC",
                      email_verified: bool = False) -> User:
    user = User(email=email, password_hash=password_hash, display_name=(display_name or None) and display_name[:80],
                timezone=timezone, email_verified=email_verified, settings=dict(DEFAULT_USER_SETTINGS))
    session.add(user)
    await session.flush()
    for i, (name, color) in enumerate(STARTER_LISTS):
        session.add(UserList(user_id=user.id, name=name, color=color, position=i))
    return user


async def start_session(session: AsyncSession, response: Response, user: User) -> None:
    """Sign the user in on this browser. Commits."""
    s = get_settings()
    token = new_token()
    session.add(UserSession(token_hash=hash_token(token), user_id=user.id,
                            expires_at=utcnow() + timedelta(days=s.session_days)))
    await session.commit()
    response.set_cookie(
        SESSION_COOKIE, token, max_age=s.session_days * 86400, httponly=True,
        secure=s.cookie_secure, samesite="lax", path="/",
    )


async def find_by_identity(session: AsyncSession, provider: str, provider_user_id: str) -> User | None:
    return await session.scalar(
        select(User).join(Identity, Identity.user_id == User.id)
        .where(Identity.provider == provider, Identity.provider_user_id == provider_user_id)
    )


async def link_identity(session: AsyncSession, user_id: int, provider: str, provider_user_id: str) -> None:
    """Let this external account sign in as the user, unless it already signs in as someone."""
    if not provider_user_id or await find_by_identity(session, provider, provider_user_id):
        return
    session.add(Identity(user_id=user_id, provider=provider, provider_user_id=provider_user_id))


async def unlink_identity(session: AsyncSession, user: User, provider: str) -> None:
    """Remove a sign-in method, but never the last one (the user would be locked out)."""
    identities = (await session.scalars(select(Identity).where(Identity.user_id == user.id))).all()
    others = [i for i in identities if i.provider != provider]
    if user.password_hash or others:
        for i in identities:
            if i.provider == provider:
                await session.delete(i)


async def delete_user(session: AsyncSession, user_id: int) -> None:
    """Erase the account and everything that belongs to it. Commits."""
    # Explicit deletes: SQLite does not enforce ON DELETE CASCADE unless told to.
    await session.execute(delete(ListItem).where(or_(
        ListItem.list_id.in_(select(UserList.id).where(UserList.user_id == user_id)),
        ListItem.user_anime_id.in_(select(UserAnime.id).where(UserAnime.user_id == user_id)),
    )))
    for table in reversed(Base.metadata.sorted_tables):
        if "user_id" in table.c:
            await session.execute(table.delete().where(table.c.user_id == user_id))
    await session.execute(delete(User).where(User.id == user_id))
    await session.commit()
