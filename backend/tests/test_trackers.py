from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
import respx
from sqlalchemy import select

from app.api.routes import integrations
from app.db import utcnow
from app.models import IdMap, Integration, NowPlaying, SyncEvent, UserAnime
from app.services import trackers
from app.services.crypto import encrypt

TRAKT = "https://api.trakt.tv"
SIMKL = "https://api.simkl.com"


@pytest.fixture
def no_background(monkeypatch):
    jobs = []
    monkeypatch.setattr(integrations, "run_in_background", lambda name, *a: jobs.append(name))
    return jobs


async def connect(client, provider, extra=None) -> None:
    url = (await client.get(f"/api/integrations/{provider}/connect")).json()["url"]
    state = parse_qs(urlparse(url).query)["state"][0]
    r = await client.get(f"/api/integrations/{provider}/callback", params={"code": "c", "state": state, **(extra or {})})
    assert r.status_code == 307, r.text
    return r.headers["location"]


async def integration(session, provider) -> Integration:
    session.expire_all()
    return await session.scalar(select(Integration).where(Integration.provider == provider))


def play(watched_at, season, number, imdb="tt1"):
    return {"watched_at": watched_at, "type": "episode", "episode": {"season": season, "number": number},
            "show": {"title": "Show", "ids": {"imdb": imdb, "tvdb": 9}}}


@respx.mock
async def test_trakt_history_and_live_watching(authed, seeded, session, no_background):
    session.add(IdMap(anilist_id=1, imdb_id="tt1", tvdb_season=1))
    await session.commit()
    respx.post(f"{TRAKT}/oauth/token").respond(json={"access_token": "at", "refresh_token": "rt", "expires_in": 86400})
    respx.get(f"{TRAKT}/users/me").respond(json={"username": "sam", "ids": {"slug": "sam"}})
    await connect(authed, "trakt")
    assert no_background == ["trakt-first-sync"]
    integ = await integration(session, "trakt")
    assert integ.external_username == "sam"

    respx.get(f"{TRAKT}/sync/last_activities").respond(json={
        "episodes": {"watched_at": "2026-12-01T10:00:00.000Z"}, "movies": {"watched_at": None}})
    history = respx.get(f"{TRAKT}/sync/history/episodes").respond(json=[
        play("2026-12-01T10:00:00.000Z", 1, 3), play("2026-11-30T10:00:00.000Z", 1, 2),
        play("2026-11-29T10:00:00.000Z", 1, 1), play("2026-11-29T09:00:00.000Z", 1, 5, imdb="tt-not-anime"),
    ], headers={"X-Pagination-Page-Count": "1"})
    respx.get(f"{TRAKT}/users/me/watching").respond(json={
        "type": "episode", "started_at": (utcnow() - timedelta(minutes=5)).isoformat(),
        "expires_at": (utcnow() + timedelta(minutes=19)).isoformat(),
        "episode": {"season": 1, "number": 4}, "show": {"ids": {"imdb": "tt1"}}})

    r = await authed.post("/api/integrations/trakt/sync")
    assert r.json() == {"updated": 3}
    entry = await session.scalar(select(UserAnime))
    assert (entry.anime_id, entry.progress) == (1, 3)
    now = (await authed.get("/api/now-playing")).json()
    assert now["episode"] == 4 and round(now["duration_s"]) == 24 * 60

    # nothing new on Trakt: no history request
    respx.get(f"{TRAKT}/users/me/watching").respond(204)
    await authed.post("/api/integrations/trakt/sync")
    assert history.call_count == 1
    assert (await authed.get("/api/now-playing")).json() is None  # Trakt says nothing is playing


@respx.mock
async def test_expired_trakt_token_is_refreshed(authed, session):
    user_id = (await authed.get("/api/auth/me")).json()["id"]
    session.add(Integration(user_id=user_id, provider="trakt", encrypted_token=encrypt("old"),
                            encrypted_refresh=encrypt("rt"), expires_at=utcnow() - timedelta(minutes=1)))
    await session.commit()
    refresh = respx.post(f"{TRAKT}/oauth/token").respond(json={"access_token": "new", "refresh_token": "rt2",
                                                               "expires_in": 86400})
    respx.get(f"{TRAKT}/users/me/watching").respond(204)
    activities = respx.get(f"{TRAKT}/sync/last_activities").respond(json={})
    assert (await authed.post("/api/integrations/trakt/sync")).status_code == 200
    assert refresh.calls.last.request.content and b'"refresh_token"' in refresh.calls.last.request.content
    assert activities.calls.last.request.headers["Authorization"] == "Bearer new"


@respx.mock
async def test_revoked_access_is_reported(authed, session):
    user_id = (await authed.get("/api/auth/me")).json()["id"]
    session.add(Integration(user_id=user_id, provider="trakt", encrypted_token=encrypt("t")))
    await session.commit()
    respx.get(f"{TRAKT}/users/me/watching").respond(401)
    r = await authed.post("/api/integrations/trakt/sync")
    assert r.status_code == 400 and "Connect it again" in r.json()["detail"]
    assert "Connect it again" in (await integration(session, "trakt")).last_error


@respx.mock
async def test_simkl_counts_and_credit(authed, seeded, session, no_background):
    session.add(IdMap(anilist_id=2, mal_id=5114))
    await session.commit()
    url = (await authed.get("/api/integrations/simkl/connect")).json()["url"]
    q = parse_qs(urlparse(url).query)
    assert q["code_challenge_method"] == ["S256"] and q["scope"] == ["media:read"]
    # a callback that doesn't come from Simkl is refused
    r = await authed.get("/api/integrations/simkl/callback", params={"code": "c", "state": q["state"][0], "iss": "x"})
    assert "error" in r.headers["location"]

    token = respx.post(f"{SIMKL}/oauth2/token").respond(json={"access_token": "at", "refresh_token": "rt",
                                                              "expires_in": 604800})
    respx.post(f"{SIMKL}/users/settings").respond(json={"user": {"name": "Sam"}, "account": {"id": 7}})
    await connect(authed, "simkl", {"iss": "https://simkl.com"})
    assert b"code_verifier" in token.calls.last.request.content

    respx.get(f"{SIMKL}/sync/activities").respond(json={"anime": {"all": "2026-12-01T00:00:00Z"}})
    items = respx.get(f"{SIMKL}/sync/all-items/anime/all").respond(json={"anime": [
        {"last_watched_at": "2026-11-30T00:00:00Z", "watched_episodes_count": 5, "status": "watching",
         "show": {"title": "Alpha", "ids": {"simkl": 1, "slug": "alpha", "anilist": "1"}}},
        {"last_watched_at": "2026-12-01T00:00:00Z", "watched_episodes_count": 24, "status": "completed",
         "show": {"title": "Bravo", "ids": {"simkl": 2, "slug": "bravo", "mal": "5114"}}},
        {"watched_episodes_count": 3, "show": {"title": "Unknown", "ids": {"simkl": 3}}},
    ]})
    assert (await authed.post("/api/integrations/simkl/sync")).json() == {"updated": 2}
    assert items.calls.last.request.url.params["client_id"] == "test-simkl-id"
    progress = {e.anime_id: e.progress for e in (await session.scalars(select(UserAnime))).all()}
    assert progress == {1: 5, 2: 24}
    # later changes are fetched incrementally and credited to Simkl with a link
    respx.get(f"{SIMKL}/sync/activities").respond(json={"anime": {"all": "2026-12-02T00:00:00Z"}})
    items.respond(json={"anime": [{"last_watched_at": "2026-12-02T00:00:00Z", "watched_episodes_count": 6,
                                   "show": {"title": "Alpha", "ids": {"simkl": 1, "slug": "alpha", "anilist": 1}}}]})
    await authed.post("/api/integrations/simkl/sync")
    assert items.calls.last.request.url.params["date_from"] == "2026-12-01T00:00:00Z"
    event = await session.scalar(select(SyncEvent).where(SyncEvent.source == "simkl", SyncEvent.kind == "sync"))
    assert event.data["url"] == "https://simkl.com/anime/1/alpha"
