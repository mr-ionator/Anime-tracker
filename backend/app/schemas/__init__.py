"""Request bodies (pydantic) and response serializers."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, EmailStr, Field

Status = Literal["watching", "completed", "plan_to_watch", "on_hold", "dropped"]


# ---------------------------------------------------------------- serializers


def anime_to_dict(a) -> dict:
    if a is None:
        return {}
    return {
        "id": a.id,
        "mal_id": a.mal_id,
        "title": a.title_english or a.title_romaji or a.title_native,
        "title_romaji": a.title_romaji,
        "title_english": a.title_english,
        "title_native": a.title_native,
        "poster": a.poster,
        "color": a.color,
        "banner": a.banner,
        "description": a.description,
        "episodes": a.episodes,
        "episode_duration": a.episode_duration,
        "format": a.format,
        "airing_status": a.airing_status,
        "season": a.season,
        "season_year": a.season_year,
        "genres": a.genres or [],
        "tags": a.tags or [],
        "studios": a.studios or [],
        "average_score": a.average_score,
        "popularity": a.popularity,
        "next_airing": a.next_airing,
    }


def media_to_dict(m: dict) -> dict:
    """Serialize a raw AniList media object the same way as a catalog row (used by explore)."""
    title = m.get("title") or {}
    cover = m.get("coverImage") or {}
    return {
        "id": m["id"],
        "mal_id": m.get("idMal"),
        "title": title.get("english") or title.get("romaji") or title.get("native"),
        "title_romaji": title.get("romaji"),
        "title_english": title.get("english"),
        "title_native": title.get("native"),
        "poster": cover.get("extraLarge") or cover.get("large"),
        "color": cover.get("color"),
        "banner": m.get("bannerImage"),
        "description": m.get("description"),
        "episodes": m.get("episodes"),
        "episode_duration": m.get("duration"),
        "format": m.get("format"),
        "airing_status": m.get("status"),
        "season": m.get("season"),
        "season_year": m.get("seasonYear"),
        "genres": m.get("genres") or [],
        "tags": [{"name": t["name"], "rank": t.get("rank") or 0} for t in (m.get("tags") or [])
                 if not t.get("isMediaSpoiler")][:20],
        "studios": [s["name"] for s in ((m.get("studios") or {}).get("nodes") or [])],
        "average_score": m.get("averageScore"),
        "popularity": m.get("popularity"),
        "next_airing": m.get("nextAiringEpisode"),
    }


def entry_to_dict(e, list_ids: list[int] | None = None) -> dict:
    return {
        "id": e.id,
        "anime_id": e.anime_id,
        "status": e.status,
        "progress": e.progress,
        "score": e.score,
        "notes": e.notes,
        "started_at": e.started_at.isoformat() if e.started_at else None,
        "completed_at": e.completed_at.isoformat() if e.completed_at else None,
        "last_watched_at": e.last_watched_at.isoformat() if e.last_watched_at else None,
        "updated_at": e.updated_at.isoformat() if e.updated_at else None,
        "source": e.source,
        "list_ids": list_ids or [],
        "anime": anime_to_dict(e.anime),
    }


def user_to_dict(u) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "has_password": bool(u.password_hash),
        "display_name": u.display_name,
        "plan": u.plan,
        "timezone": u.timezone,
        "settings": u.settings or {},
    }


# ---------------------------------------------------------------- requests


class SignupIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=200)
    display_name: str | None = Field(default=None, max_length=80)
    timezone: str | None = None


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class ForgotIn(BaseModel):
    email: EmailStr


class ResetIn(BaseModel):
    token: str = Field(min_length=20, max_length=100)
    password: str = Field(min_length=8, max_length=200)


class DeleteAccountIn(BaseModel):
    confirm: Literal["DELETE"]


class StremioLinkIn(BaseModel):
    code: str = Field(pattern="^[A-Za-z0-9]{3,16}$")


class MeUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=80)
    timezone: str | None = None
    settings: dict | None = None


class EntryCreate(BaseModel):
    anime_id: int
    status: Status = "plan_to_watch"
    progress: int | None = Field(default=None, ge=0)
    score: float | None = Field(default=None, ge=0, le=10)
    list_ids: list[int] = []


class BulkAdd(BaseModel):
    anime_ids: list[int] = Field(min_length=1, max_length=100)
    status: Status | None = None
    list_ids: list[int] = []


class EntryUpdate(BaseModel):
    status: Status | None = None
    progress: int | None = Field(default=None, ge=0)
    score: float | None = Field(default=None, ge=0, le=10)
    clear_score: bool = False
    notes: str | None = Field(default=None, max_length=5000)
    list_ids: list[int] | None = None
    started_at: date | None = None
    completed_at: date | None = None


class ListCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    color: str = Field(default="#6366f1", pattern=r"^#[0-9a-fA-F]{6}$")


class ListUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


class ListReorder(BaseModel):
    ids: list[int]


class ListItemsIn(BaseModel):
    entry_ids: list[int]


class StremioConnect(BaseModel):
    auth_key: str = Field(min_length=10, max_length=200)


class MatchIn(BaseModel):
    anime_id: int
    episode_offset: int = Field(default=0, ge=0, le=5000)
