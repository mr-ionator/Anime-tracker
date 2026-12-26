"""Stremio API adapter.

Stremio has no official public API; this uses the same endpoints as the Stremio web client
(api.strem.io). Keep every Stremio-specific detail in this module so it can be replaced
(e.g. by a Stremio addon-based scrobbler) without touching the rest of the app.
"""

import re
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

from app.config import get_settings


class StremioError(Exception):
    pass


class StremioAuthError(StremioError):
    pass


class StremioClient:
    def __init__(self, auth_key: str, base_url: str | None = None):
        self.auth_key = auth_key.strip().strip('"')
        self.base_url = (base_url or get_settings().stremio_api_url).rstrip("/")

    async def _call(self, method: str, payload: dict) -> object:
        body = {"authKey": self.auth_key, **payload}
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(f"{self.base_url}/{method}", json=body)
        try:
            data = resp.json()
        except ValueError as exc:
            raise StremioError(f"Stremio returned HTTP {resp.status_code}") from exc
        err = data.get("error") if isinstance(data, dict) else None
        if err:
            message = err.get("message", str(err)) if isinstance(err, dict) else str(err)
            code = err.get("code") if isinstance(err, dict) else None
            if code == 1 or "session" in message.lower() or "auth" in message.lower():
                raise StremioAuthError(message)
            raise StremioError(message)
        if resp.status_code >= 400:
            raise StremioError(f"Stremio returned HTTP {resp.status_code}")
        return data.get("result")

    async def get_user(self) -> dict:
        result = await self._call("getUser", {})
        if not isinstance(result, dict):
            raise StremioAuthError("Invalid auth key")
        return result

    async def library_meta(self) -> list[tuple[str, str]]:
        """[(item_id, mtime)] for every library item (cheap; used to detect changes)."""
        result = await self._call("datastoreMeta", {"collection": "libraryItem"})
        out = []
        for row in result or []:
            if isinstance(row, (list, tuple)) and len(row) >= 2:
                out.append((str(row[0]), str(row[1])))
        return out

    async def library_items(self, ids: list[str]) -> list[dict]:
        items: list[dict] = []
        for i in range(0, len(ids), 100):
            result = await self._call(
                "datastoreGet", {"collection": "libraryItem", "ids": ids[i : i + 100], "all": False}
            )
            items.extend(r for r in (result or []) if isinstance(r, dict))
        return items


# ---------------------------------------------------------------- parsing helpers

_NUM = re.compile(r"^\d+$")


@dataclass(frozen=True)
class ParsedVideo:
    provider: str  # kitsu | imdb | tmdb | mal | anilist | unknown
    base_id: str  # provider-specific id, e.g. "12345" or "tt0388629"
    season: int | None
    episode: int  # 1-based episode within season (1 for movies)


def parse_video_id(item_id: str, video_id: str | None) -> ParsedVideo:
    """Turn Stremio ids like 'kitsu:1376:12', 'tt0388629:1:5', 'tt0245429' into structured data."""
    vid = (video_id or item_id or "").strip()
    parts = vid.split(":")
    if parts[0].startswith("tt"):
        nums = [int(p) for p in parts[1:] if _NUM.match(p)]
        if len(nums) >= 2:
            return ParsedVideo("imdb", parts[0], nums[0], max(nums[1], 1))
        return ParsedVideo("imdb", parts[0], None, 1)
    prefix = parts[0].lower()
    if prefix in ("kitsu", "mal", "anilist", "tmdb") and len(parts) >= 2 and _NUM.match(parts[1]):
        nums = [int(p) for p in parts[2:] if _NUM.match(p)]
        if len(nums) >= 2:  # some addons use provider:id:season:episode
            return ParsedVideo(prefix, parts[1], nums[0], max(nums[1], 1))
        episode = nums[0] if nums else 1
        return ParsedVideo(prefix, parts[1], None, max(episode, 1))
    return ParsedVideo("unknown", parts[0], None, 1)


def parse_stremio_time(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def watch_ratio(state: dict) -> float:
    duration = state.get("duration") or 0
    offset = state.get("timeOffset") or 0
    if duration <= 0:
        return 0.0
    return max(0.0, min(1.0, offset / duration))


def is_watched(state: dict, threshold: float) -> bool:
    return bool(state.get("flaggedWatched")) or watch_ratio(state) >= threshold


# ---------------------------------------------------------------- sign in by link


async def _link_call(path: str, params: dict) -> dict:
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(f"{get_settings().stremio_link_url}/{path}", params=params)
    resp.raise_for_status()
    return resp.json().get("result") or {}


async def create_link() -> dict:
    """A code and the stremio.com page where the user approves it."""
    result = await _link_call("create", {"type": "Create"})
    if not result.get("code") or not result.get("link"):
        raise StremioError("Stremio did not return a sign-in link")
    return {"code": result["code"], "link": result["link"]}


async def read_link(code: str) -> str | None:
    """The auth key once the user has approved the code; None while still waiting."""
    return (await _link_call("read", {"type": "Read", "code": code})).get("authKey")
