from datetime import datetime

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, UTCDateTime, utcnow

PROVIDERS = ("stremio", "anilist", "mal", "trakt", "simkl")


class Integration(Base):
    __tablename__ = "integrations"
    __table_args__ = (UniqueConstraint("user_id", "provider"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(20))
    encrypted_token: Mapped[str] = mapped_column(Text)
    encrypted_refresh: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    external_user_id: Mapped[str | None] = mapped_column(String(64))
    external_username: Mapped[str | None] = mapped_column(String(255))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_error: Mapped[str | None] = mapped_column(String(500))
    # Where the last sync stopped (e.g. Trakt/Simkl activity timestamps), so the next one asks only for changes.
    sync_state: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class OAuthState(Base):
    __tablename__ = "oauth_states"

    state: Mapped[str] = mapped_column(String(64), primary_key=True)
    # None while the flow is signing someone in (no account yet).
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20))
    code_verifier: Mapped[str | None] = mapped_column(String(128))
    browser_hash: Mapped[str | None] = mapped_column(String(64))
    app_challenge: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class StremioItem(Base):
    """Last-seen state of one Stremio library item, plus how it maps to the catalog."""

    __tablename__ = "stremio_items"
    __table_args__ = (UniqueConstraint("user_id", "stremio_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    stremio_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(512))
    type: Mapped[str | None] = mapped_column(String(20))
    poster: Mapped[str | None] = mapped_column(String(1024))
    last_mtime: Mapped[str | None] = mapped_column(String(64))
    last_video_id: Mapped[str | None] = mapped_column(String(128))
    last_season: Mapped[int | None] = mapped_column(Integer)
    last_episode: Mapped[int | None] = mapped_column(Integer)
    last_ratio: Mapped[float | None] = mapped_column()
    last_watched_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # matched | unmatched | not_anime | ignored
    match_status: Mapped[str] = mapped_column(String(20), default="unmatched")
    matched_anime_id: Mapped[int | None] = mapped_column(ForeignKey("anime.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class StremioOverride(Base):
    """User-chosen mapping for a Stremio id (+season) that automatic matching couldn't resolve."""

    __tablename__ = "stremio_overrides"
    __table_args__ = (UniqueConstraint("user_id", "stremio_id", "season"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    stremio_id: Mapped[str] = mapped_column(String(64))
    season: Mapped[int] = mapped_column(Integer, default=-1)  # -1 = any season
    anime_id: Mapped[int] = mapped_column(ForeignKey("anime.id", ondelete="CASCADE"))
    episode_offset: Mapped[int] = mapped_column(Integer, default=0)


class PushQueue(Base):
    """Debounced, retried push of a library entry to AniList / MAL."""

    __tablename__ = "push_queue"
    __table_args__ = (UniqueConstraint("user_id", "anime_id", "provider"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    anime_id: Mapped[int] = mapped_column(Integer)
    provider: Mapped[str] = mapped_column(String(20))
    due_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(String(500))


class AddonKey(Base):
    """The secret in a user's personal Stremio addon link."""

    __tablename__ = "addon_keys"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    encrypted_token: Mapped[str] = mapped_column(Text)  # kept so the link can be shown again
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class NowPlaying(Base):
    """What a user is watching right now, from the addon (playback started) and Stremio (saved position)."""

    __tablename__ = "now_playing"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    anime_id: Mapped[int] = mapped_column(ForeignKey("anime.id", ondelete="CASCADE"))
    episode: Mapped[int] = mapped_column(Integer)
    video_id: Mapped[str] = mapped_column(String(128))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    position_s: Mapped[float] = mapped_column(Float, default=0)
    position_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)  # when position_s was true
    duration_s: Mapped[float | None] = mapped_column(Float)
    paused: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str] = mapped_column(String(20))  # addon | stremio
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
