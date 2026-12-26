import httpx
import respx
from sqlalchemy import select

from app.models import IdMap, Integration, StremioItem, User, WatchLog
from app.services.crypto import encrypt
from tests.conftest import signup

STREMIO = "https://api.strem.io/api"


async def test_auth_flow(client):
    user = await signup(client)
    assert user["email"] == "a@example.com"
    assert (await client.get("/api/auth/me")).status_code == 200
    assert (await client.post("/api/auth/signup", json={"email": "A@example.com", "password": "password123"})).status_code == 409
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 401
    bad = await client.post("/api/auth/login", json={"email": "a@example.com", "password": "nope-nope"})
    assert bad.status_code == 401
    ok = await client.post("/api/auth/login", json={"email": "a@example.com", "password": "password123"})
    assert ok.status_code == 200
    assert (await client.get("/api/auth/me")).json()["email"] == "a@example.com"


async def test_multi_tenant_isolation(seeded, new_client):
    async with await new_client() as a, await new_client() as b:
        await signup(a, "a@example.com")
        await signup(b, "b@example.com")
        entry = (await a.post("/api/library", json={"anime_id": 1, "status": "watching"})).json()
        a_lists = (await a.get("/api/lists")).json()
        assert (await b.get("/api/library")).json()["entries"] == []
        assert (await b.get(f"/api/library/{entry['id']}")).status_code == 404
        assert (await b.patch(f"/api/library/{entry['id']}", json={"progress": 3})).status_code == 404
        assert (await b.delete(f"/api/library/{entry['id']}")).status_code == 404
        assert (await b.post(f"/api/lists/{a_lists[0]['id']}/items", json={"entry_ids": [entry["id"]]})).status_code == 404
        # B can't sneak A's list onto its own entry either
        b_entry = (await b.post("/api/library", json={"anime_id": 2, "list_ids": [a_lists[0]["id"]]})).json()
        assert b_entry["list_ids"] == []


async def test_lists_and_membership(authed, seeded):
    c = authed
    lists = (await c.get("/api/lists")).json()
    assert [l["name"] for l in lists] == ["Favorites", "Comfort watches", "Rewatch"]
    isekai = (await c.post("/api/lists", json={"name": "Isekai", "color": "#22c55e"})).json()
    assert (await c.post("/api/lists", json={"name": "Isekai"})).status_code == 409
    e1 = (await c.post("/api/library", json={"anime_id": 1, "status": "plan_to_watch",
                                              "list_ids": [isekai["id"], lists[0]["id"]]})).json()
    assert sorted(e1["list_ids"]) == sorted([isekai["id"], lists[0]["id"]])
    await c.post("/api/library", json={"anime_id": 2, "status": "watching"})
    only = (await c.get("/api/library", params={"list_id": isekai["id"]})).json()["entries"]
    assert [e["anime_id"] for e in only] == [1]
    # replace membership
    e1 = (await c.patch(f"/api/library/{e1['id']}", json={"list_ids": [lists[1]["id"]]})).json()
    assert e1["list_ids"] == [lists[1]["id"]]
    counts = {l["name"]: l["count"] for l in (await c.get("/api/lists")).json()}
    assert counts["Comfort watches"] == 1 and counts["Isekai"] == 0
    assert (await c.delete(f"/api/lists/{isekai['id']}")).status_code == 204
    bulk = (await c.post("/api/library/bulk", json={"anime_ids": [1, 2, 3], "list_ids": [lists[2]["id"]]})).json()
    assert bulk == {"added": 1, "updated": 2}
    assert (await c.get("/api/lists")).json()[2]["count"] == 3


async def test_progress_status_and_stats(authed, seeded):
    c = authed
    e = (await c.post("/api/library", json={"anime_id": 1, "status": "plan_to_watch"})).json()
    e = (await c.post(f"/api/library/{e['id']}/increment")).json()
    assert e["status"] == "watching" and e["progress"] == 1 and e["started_at"]
    e = (await c.patch(f"/api/library/{e['id']}", json={"progress": 12, "score": 8.5})).json()
    assert e["status"] == "completed" and e["completed_at"]
    stats = (await c.get("/api/stats", params={"range": "month"})).json()
    assert stats["summary"]["this_month"]["episodes"] == 12
    assert stats["summary"]["this_month"]["hours"] == 4.8
    assert stats["summary"]["this_month"]["completed"] == 1
    # Correction lowers progress and forgets the extra logged episodes.
    e = (await c.patch(f"/api/library/{e['id']}", json={"progress": 5})).json()
    assert e["status"] == "watching"
    stats = (await c.get("/api/stats")).json()
    assert stats["summary"]["all_time"]["episodes"] == 5
    # Marking completed fills the remaining episodes.
    e = (await c.patch(f"/api/library/{e['id']}", json={"status": "completed"})).json()
    assert e["progress"] == 12
    stats = (await c.get("/api/stats")).json()
    # 7 remaining episodes were filled in at once: all-time only, not this month.
    assert stats["summary"]["all_time"]["episodes"] == 12
    assert stats["summary"]["this_month"]["episodes"] == 5
    activity = (await c.get("/api/activity")).json()
    assert any(a["kind"] == "status" for a in activity)


async def _connect_stremio(session, email="a@example.com"):
    user = await session.scalar(select(User).where(User.email == email))
    session.add(Integration(user_id=user.id, provider="stremio", encrypted_token=encrypt("test-auth-key-123")))
    session.add_all([
        IdMap(anilist_id=1, mal_id=100001, kitsu_id=500, imdb_id="tt1111111", tvdb_season=1, type="TV"),
    ])
    await session.commit()
    return user


def _item(item_id, video_id, offset, duration=1_440_000, name="Show", last="2026-12-08T20:00:00.000Z"):
    return {"_id": item_id, "name": name, "type": "series", "poster": None, "removed": False, "temp": True,
            "state": {"video_id": video_id, "timeOffset": offset, "duration": duration, "lastWatched": last,
                      "flaggedWatched": 0, "timesWatched": 0}}


@respx.mock
async def test_stremio_sync_end_to_end(authed, seeded, session):
    c = authed
    user_id = (await _connect_stremio(session)).id
    meta = respx.post(f"{STREMIO}/datastoreMeta")
    get = respx.post(f"{STREMIO}/datastoreGet")

    meta.mock(return_value=httpx.Response(200, json={"result": [
        ["kitsu:500", 1], ["kitsu:999", 1], ["tt0903747", 1],
    ]}))
    get.mock(return_value=httpx.Response(200, json={"result": [
        _item("kitsu:500", "kitsu:500:3", 1_300_000, name="Alpha"),  # finished ep 3
        _item("kitsu:999", "kitsu:999:2", 100_000, name="Mystery Anime"),  # unknown kitsu id
        _item("tt0903747", "tt0903747:1:1", 1_300_000, name="Breaking Bad"),  # not anime
    ]}))
    r = await c.post("/api/integrations/stremio/sync")
    assert r.status_code == 200, r.text
    assert r.json()["unmatched"] == 1
    lib = (await c.get("/api/library")).json()["entries"]
    assert [(e["anime_id"], e["progress"], e["status"]) for e in lib] == [(1, 3, "watching")]
    # First sync only logs the episode we have evidence for.
    logs = (await session.scalars(select(WatchLog.episode).where(WatchLog.user_id == user_id))).all()
    assert logs == [3]

    # Nothing changed => nothing fetched.
    get.reset()
    await c.post("/api/integrations/stremio/sync")
    assert get.call_count == 0

    # Moved on to ep 5 (just started) => eps 4 counted, 5 not yet.
    meta.mock(return_value=httpx.Response(200, json={"result": [["kitsu:500", 2], ["kitsu:999", 1], ["tt0903747", 1]]}))
    get.mock(return_value=httpx.Response(200, json={"result": [
        _item("kitsu:500", "kitsu:500:5", 60_000, name="Alpha", last="2026-12-09T20:00:00.000Z")]}))
    r = await c.post("/api/integrations/stremio/sync")
    assert r.json()["updated"] == ["Alpha → ep 4"]
    session.expire_all()
    logs = (await session.scalars(select(WatchLog.episode).where(WatchLog.user_id == user_id))).all()
    assert sorted(logs) == [3, 4]

    # Needs-matching queue: link the unknown item to "Bravo" (id 2).
    unmatched = (await c.get("/api/stremio/items", params={"status": "unmatched"})).json()
    assert [u["name"] for u in unmatched] == ["Mystery Anime"]
    not_anime = (await c.get("/api/stremio/items", params={"status": "not_anime"})).json()
    assert [u["name"] for u in not_anime] == ["Breaking Bad"]
    r = await c.post(f"/api/stremio/items/{unmatched[0]['id']}/match", json={"anime_id": 2})
    assert r.status_code == 200
    lib = {e["anime_id"]: e for e in (await c.get("/api/library")).json()["entries"]}
    assert lib[2]["progress"] == 1  # on ep 2 => ep 1 done
    assert (await c.get("/api/stremio/items")).json() == []


@respx.mock
async def test_stremio_bad_token(authed):
    respx.post(f"{STREMIO}/getUser").mock(
        return_value=httpx.Response(200, json={"error": {"message": "Session does not exist", "code": 1}})
    )
    r = await authed.put("/api/integrations/stremio", json={"auth_key": "definitely-not-valid"})
    assert r.status_code == 400
    integrations = (await authed.get("/api/integrations")).json()
    assert integrations[0]["provider"] == "stremio" and not integrations[0]["connected"]


async def test_adding_as_completed_is_backfill(authed, seeded):
    await authed.post("/api/library", json={"anime_id": 2, "status": "completed"})
    stats = (await authed.get("/api/stats")).json()
    assert stats["summary"]["all_time"]["episodes"] == 24
    assert stats["summary"]["this_month"]["episodes"] == 0
    assert stats["summary"]["this_month"]["completed"] == 1


async def test_upsert_media_dedupes_within_batch(session):
    from app.services.anilist import upsert_media

    m = {"id": 777, "title": {"english": "Dup"}, "genres": ["Action"]}
    rows = await upsert_media(session, [m, dict(m, episodes=12), m])
    await session.commit()
    assert list(rows) == [777]


def _unplayed(item_id, name, kind="series"):
    return {"_id": item_id, "name": name, "type": kind, "poster": None, "removed": False, "temp": False,
            "state": {"video_id": None, "timeOffset": 0, "duration": 0, "lastWatched": None}}


@respx.mock
async def test_library_items_never_played_are_not_flagged(authed, seeded, session):
    await _connect_stremio(session)
    session.add(IdMap(anilist_id=2, tmdb_movie_id=4242, type="MOVIE"))
    await session.commit()
    ids = [["tt0903747", 1], ["tt1111111", 1], ["kitsu:500", 1], ["tmdb:777", 1], ["tmdb:4242", 1], ["onepace", 1]]
    respx.post(f"{STREMIO}/datastoreMeta").mock(return_value=httpx.Response(200, json={"result": ids}))
    respx.post(f"{STREMIO}/datastoreGet").mock(return_value=httpx.Response(200, json={"result": [
        _unplayed("tt0903747", "Breaking Bad"), _unplayed("tt1111111", "Alpha"), _unplayed("kitsu:500", "Alpha"),
        _unplayed("tmdb:777", "Some Film", "movie") | {"state": {"video_id": "tmdb:777", "timeOffset": 10,
                                                                 "duration": 100, "lastWatched": "2026-12-08T20:00:00.000Z"}},
        _unplayed("tmdb:4242", "Anime Film", "movie"), _unplayed("onepace", "One Pace"),
    ]}))
    assert (await authed.post("/api/integrations/stremio/sync")).json()["unmatched"] == 0
    assert (await authed.get("/api/stremio/items", params={"status": "unmatched"})).json() == []
    not_anime = (await authed.get("/api/stremio/items", params={"status": "not_anime"})).json()
    assert sorted(i["name"] for i in not_anime) == ["Breaking Bad", "Some Film"]
    rows = dict((await session.execute(select(StremioItem.stremio_id, StremioItem.match_status))).all())
    assert rows["tt1111111"] == rows["kitsu:500"] == rows["tmdb:4242"] == "matched"
    assert rows["onepace"] == "unplayed"  # unknown id: asked about only once it's played


async def test_split_season_uses_id_map_offsets(session, seeded):
    from app.services import matching
    from app.services.stremio import parse_video_id
    session.add_all([IdMap(anilist_id=1, imdb_id="tt5", tvdb_season=3, type="TV"),
                     IdMap(anilist_id=2, imdb_id="tt5", tvdb_season=3, episode_offset=12, type="TV")])
    await session.commit()
    for vid, expected in [("tt5:3:12", (1, 12)), ("tt5:3:13", (2, 1))]:
        p = parse_video_id("tt5", vid)
        m = await matching.resolve(session, 0, "tt5", p)
        assert (m.anime_id, p.episode - m.episode_offset) == expected
