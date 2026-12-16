"""Single-use `state` values that tie an OAuth redirect back to whoever started it."""

from datetime import timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utcnow
from app.models import OAuthState
from app.services.crypto import new_token

STATE_LIFETIME = timedelta(hours=1)


async def new_state(session: AsyncSession, user_id: int | None, provider: str, verifier: str | None = None,
                    **fields) -> str:
    """`user_id` is None when the flow signs someone in rather than linking an account. Commits."""
    await session.execute(delete(OAuthState).where(OAuthState.created_at < utcnow() - STATE_LIFETIME))
    state = new_token(24)
    session.add(OAuthState(state=state, user_id=user_id, provider=provider, code_verifier=verifier, **fields))
    await session.commit()
    return state


def is_expired(row: OAuthState) -> bool:
    return row.created_at < utcnow() - STATE_LIFETIME
