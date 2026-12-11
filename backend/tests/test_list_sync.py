"""AniList / MyAnimeList: OAuth connect, import, and outbound pushes (all HTTP mocked)."""

import asyncio
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import respx
from sqlalchemy import select, update

from app import worker
from app.db import utcnow
from app.models import Integration, PushQueue
from app.services.list_sync import process_push_queue
from tests.conftest import signup

GRAPHQL = "https://graphql.anilist.co"


def media(id_, title, episodes=12, mal_id=None):
    return {"id": id_, "idMal": mal_id or id_ + 100000, "title": {"english": title}, "episodes": episodes,
            "duration": 24, "format": "TV", "status": "FINISHED", "genres": ["Action"]}


ANILIST_LIST = [
    # finished long ago, with a date
    {"status": "COMPLETED", "progress": 12, "score": 9.0, "updatedAt": 1600000000,
     "startedAt": {"year": 2020, "month": 1, "day": 1}, "completedAt": {"year": 2020, "month": 2, "day": 1},
     "media": media(1, "Alpha")},
    # no dates at all
    {"status": "DROPPED", "progress": 5, "score": 0, "updatedAt": None, "startedAt": {}, "completedAt": {},
     "media": media(2, "Bravo", 24)},
    {"status": "PLANNING", "progress": 0, "score": 0, "updatedAt": None, "startedAt": {}, "completedAt": {},
     "media": media(3, "Charlie")},
]


def fake_anilist(saved: list, fail_auth: bool = False):
    def handler(request: httpx.Request):
        body = json.loads(request.content)
        q, v = body["query"], body.get("variables", {})
        if fail_auth:
            return httpx.Response(400, json={"errors": [{"message": "Invalid token"}]})
        if "Viewer" in q:
            return httpx.Response(200, json={"data": {"Viewer": {"id": 42, "name": "tester"}}})
        if "MediaListCollection" in q:
            return httpx.Response(200, json={"data": {"MediaListCollection": {"lists": [{"entries": ANILIST_LIST}]}}})
        if "SaveMediaListEntry" in q:
            saved.append(v)
            return httpx.Response(200, json={"data": {"SaveMediaListEntry": {"id": 1}}})
        if "idMal_in" in q:
            medias = [media(1, "Alpha", mal_id=501), media(2, "Bravo", 24, mal_id=502)]
            return httpx.Response(200, json={"data": {"Page": {"media": medias}}})
        return httpx.Response(200, json={"data": {"Page": {"media": []}}})

    return handler


async def finish_background_jobs():
    await asyncio.gather(*list(worker._tasks))


async def make_pushes_due(session):
    await session.execute(update(PushQueue).values(due_at=utcnow() - timedelta(seconds=1)))
    await session.commit()


async def connect_anilist(client):
    url = (await client.get("/api/integrations/anilist/connect")).json()["url"]
    query = parse_qs(urlparse(url).query)
    assert query["client_id"] == ["test-anilist-id"]
    assert query["redirect_uri"] == ["http://test/api/integrations/anilist/callback"]
    r = await client.get("/api/integrations/anilist/callback", params={"code": "abc", "state": query["state"][0]})
    assert r.status_code == 307, r.text
    assert r.headers["location"] == "http://app.test/integrations?connected=anilist"
    await finish_background_jobs()


@respx.mock
async def test_anilist_connect_imports_list_without_inflating_stats(authed):
    respx.post("https://anilist.co/api/v2/oauth/token").mock(
        return_value=httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
    )
    respx.post(GRAPHQL).mock(side_effect=fake_anilist([]))
    await connect_anilist(authed)

    entries = {e["anime_id"]: e for e in (await authed.get("/api/library")).json()["entries"]}
    assert (entries[1]["status"], entries[1]["progress"], entries[1]["score"]) == ("completed", 12, 9.0)
    assert entries[1]["completed_at"].startswith("2020-02-01")
    assert (entries[2]["status"], entries[2]["progress"]) == ("dropped", 5)  # not turned into "watching"
    assert entries[2]["started_at"] is None and entries[2]["last_watched_at"] is None
    assert entries[3]["status"] == "plan_to_watch"

    stats = (await authed.get("/api/stats", params={"range": "month"})).json()
    assert stats["summary"]["this_month"] == {"episodes": 0, "hours": 0.0, "completed": 0, "started": 0,
                                              "anime_watched": 0}
    assert stats["summary"]["all_time"]["episodes"] == 17
    assert stats["summary"]["all_time"]["completed"] == 1

    info = {i["provider"]: i for i in (await authed.get("/api/integrations")).json()}
    assert info["anilist"]["connected"] and info["anilist"]["username"] == "tester"
    assert info["anilist"]["last_sync_at"] and not info["anilist"]["last_error"]


@respx.mock
async def test_changes_are_pushed_to_anilist(authed, session):
    saved: list = []
    respx.post("https://anilist.co/api/v2/oauth/token").mock(
        return_value=httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
    )
    respx.post(GRAPHQL).mock(side_effect=fake_anilist(saved))
    await connect_anilist(authed)

    entries = {e["anime_id"]: e for e in (await authed.get("/api/library")).json()["entries"]}
    await authed.patch(f"/api/library/{entries[3]['id']}", json={"progress": 2, "score": 7})
    await make_pushes_due(session)
    assert await process_push_queue(session) == 1
    assert saved == [{"mediaId": 3, "status": "CURRENT", "progress": 2, "scoreRaw": 70}]


@respx.mock
async def test_pushes_wait_for_first_import(authed, session, seeded):
    saved: list = []
    respx.post(GRAPHQL).mock(side_effect=fake_anilist(saved))
    me = (await authed.get("/api/auth/me")).json()
    from app.services.crypto import encrypt

    session.add(Integration(user_id=me["id"], provider="anilist", encrypted_token=encrypt("tok")))
    await session.commit()
    await authed.post("/api/library", json={"anime_id": 1, "status": "watching", "progress": 1})
    await make_pushes_due(session)
    assert await process_push_queue(session) == 0
    assert saved == []


@respx.mock
async def test_expired_anilist_token_is_reported(authed, session, seeded):
    respx.post(GRAPHQL).mock(side_effect=fake_anilist([], fail_auth=True))
    me = (await authed.get("/api/auth/me")).json()
    from app.services.crypto import encrypt

    session.add(Integration(user_id=me["id"], provider="anilist", encrypted_token=encrypt("tok"),
                            last_sync_at=utcnow()))
    await session.commit()
    await authed.post("/api/library", json={"anime_id": 1, "status": "watching"})
    await make_pushes_due(session)
    await process_push_queue(session)
    info = {i["provider"]: i for i in (await authed.get("/api/integrations")).json()}
    assert "reconnect" in info["anilist"]["last_error"]
    assert info["anilist"]["pending_pushes"] == 0


@respx.mock
async def test_oauth_state_is_bound_to_the_user_who_started_it(new_client, session):
    token_route = respx.post("https://anilist.co/api/v2/oauth/token")
    async with await new_client() as attacker, await new_client() as victim:
        await signup(attacker, "attacker@example.com")
        await signup(victim, "victim@example.com")
        url = (await attacker.get("/api/integrations/anilist/connect")).json()["url"]
        state = parse_qs(urlparse(url).query)["state"][0]
        r = await victim.get("/api/integrations/anilist/callback", params={"code": "abc", "state": state})
        assert r.status_code == 400
    assert token_route.call_count == 0
    assert (await session.scalars(select(Integration))).all() == []


@respx.mock
async def test_mal_connect_import_and_push(authed, session):
    token_route = respx.post("https://myanimelist.net/v1/oauth2/token").mock(
        return_value=httpx.Response(200, json={"access_token": "mtok", "refresh_token": "mref", "expires_in": 3600})
    )
    respx.get("https://api.myanimelist.net/v2/users/@me").mock(
        return_value=httpx.Response(200, json={"id": 7, "name": "maluser"})
    )
    list_route = respx.get(url__startswith="https://api.myanimelist.net/v2/users/@me/animelist").mock(
        return_value=httpx.Response(200, json={"data": [
            {"node": {"id": 501}, "list_status": {"status": "completed", "score": 8, "num_episodes_watched": 12,
                                                  "finish_date": "2021-05-04"}},
            {"node": {"id": 502}, "list_status": {"status": "watching", "score": 0, "num_episodes_watched": 3}},
            {"node": {"id": 999}, "list_status": {"status": "watching", "num_episodes_watched": 1}},
        ], "paging": {}})
    )
    respx.post(GRAPHQL).mock(side_effect=fake_anilist([]))
    patch = respx.patch("https://api.myanimelist.net/v2/anime/502/my_list_status").mock(
        return_value=httpx.Response(200, json={})
    )

    url = (await authed.get("/api/integrations/mal/connect")).json()["url"]
    query = parse_qs(urlparse(url).query)
    assert query["code_challenge_method"] == ["plain"]
    r = await authed.get("/api/integrations/mal/callback", params={"code": "abc", "state": query["state"][0]})
    assert r.headers["location"] == "http://app.test/integrations?connected=mal"
    await finish_background_jobs()
    sent = parse_qs(token_route.calls[0].request.content.decode())
    assert sent["code_verifier"] == query["code_challenge"]
    assert "finish_date" in str(list_route.calls[0].request.url)

    entries = {e["anime_id"]: e for e in (await authed.get("/api/library")).json()["entries"]}
    assert (entries[1]["status"], entries[1]["progress"]) == ("completed", 12)
    assert entries[1]["completed_at"].startswith("2021-05-04")
    assert (entries[2]["status"], entries[2]["progress"]) == ("watching", 3)
    activity = [a["message"] for a in (await authed.get("/api/activity")).json()]
    assert "Imported 2 entries from MyAnimeList (1 not found on AniList)" in activity

    await authed.post(f"/api/library/{entries[2]['id']}/increment")
    await make_pushes_due(session)
    assert await process_push_queue(session) == 1
    assert parse_qs(patch.calls[0].request.content.decode()) == {"status": ["watching"], "num_watched_episodes": ["4"]}
