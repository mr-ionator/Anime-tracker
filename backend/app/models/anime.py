from datetime import datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, UTCDateTime, utcnow


class Anime(Base):
    """Shared catalog, cached from AniList. Primary key is the AniList media id."""

    __tablename__ = "anime"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    mal_id: Mapped[int | None] = mapped_column(Integer, index=True)
    title_romaji: Mapped[str | None] = mapped_column(String(512))
    title_english: Mapped[str | None] = mapped_column(String(512))
    title_native: Mapped[str | None] = mapped_column(String(512))
    poster: Mapped[str | None] = mapped_column(String(1024))
    color: Mapped[str | None] = mapped_column(String(16))
    banner: Mapped[str | None] = mapped_column(String(1024))
    description: Mapped[str | None] = mapped_column(Text)
    episodes: Mapped[int | None] = mapped_column(Integer)
    episode_duration: Mapped[int | None] = mapped_column(Integer)  # minutes
    format: Mapped[str | None] = mapped_column(String(20))
    airing_status: Mapped[str | None] = mapped_column(String(20))
    season: Mapped[str | None] = mapped_column(String(10))
    season_year: Mapped[int | None] = mapped_column(Integer)
    genres: Mapped[list] = mapped_column(JSON, default=list)
    tags: Mapped[list] = mapped_column(JSON, default=list)  # [{"name": str, "rank": int}]
    studios: Mapped[list] = mapped_column(JSON, default=list)
    average_score: Mapped[int | None] = mapped_column(Integer)
    popularity: Mapped[int | None] = mapped_column(Integer)
    next_airing: Mapped[dict | None] = mapped_column(JSON)  # {"episode": int, "airingAt": unix}
    start_date: Mapped[dict | None] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    relations_fetched_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AnimeRelation(Base):
    """AniList community recommendations and franchise relations (SEQUEL, PREQUEL, ...)."""

    __tablename__ = "anime_relations"
    __table_args__ = (UniqueConstraint("anime_id", "related_id", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    anime_id: Mapped[int] = mapped_column(ForeignKey("anime.id", ondelete="CASCADE"), index=True)
    related_id: Mapped[int] = mapped_column(ForeignKey("anime.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(32))  # RECOMMENDATION | SEQUEL | PREQUEL | ...
    rating: Mapped[int] = mapped_column(Integer, default=0)


class IdMap(Base):
    """Cross-site id mapping (Fribb/anime-lists)."""

    __tablename__ = "id_map"
    __table_args__ = (
        Index("ix_id_map_imdb", "imdb_id"),
        Index("ix_id_map_tmdb_tv", "tmdb_tv_id"),
        Index("ix_id_map_tmdb_movie", "tmdb_movie_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    anilist_id: Mapped[int | None] = mapped_column(Integer, index=True)
    mal_id: Mapped[int | None] = mapped_column(Integer, index=True)
    kitsu_id: Mapped[int | None] = mapped_column(Integer, index=True)
    imdb_id: Mapped[str | None] = mapped_column(String(16))
    tvdb_id: Mapped[int | None] = mapped_column(BigInteger)
    tvdb_season: Mapped[int | None] = mapped_column(Integer)
    # Episodes of the TVDB season that come before this entry (Attack on Titan S3 Part 2 -> 12).
    episode_offset: Mapped[int | None] = mapped_column(Integer)
    tmdb_tv_id: Mapped[int | None] = mapped_column(Integer)
    tmdb_movie_id: Mapped[int | None] = mapped_column(Integer)
    tmdb_season: Mapped[int | None] = mapped_column(Integer)
    type: Mapped[str | None] = mapped_column(String(20))


class KVCache(Base):
    """Small key/value cache (explore pages, filter lists). Works the same on SQLite and Postgres."""

    __tablename__ = "kv_cache"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)


__all__ = ["Anime", "AnimeRelation", "IdMap", "KVCache"]
