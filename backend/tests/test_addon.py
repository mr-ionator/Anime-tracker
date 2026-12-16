from datetime import timedelta

import respx

from app import worker
from app.db import utcnow
from app.models import IdMap, Integration, NowPlaying
from app.services import now_playing
from app.services import stremio_sync


async def addon_path(client) -> str:
    r = (await client.post("/api/integrations/stremio/addon")).json()
    assert r["installed"] and r["install_url"].startswith("stremio://")
    return r["manifest_url"].removeprefix("http://test").removesuffix("/manifest.json")


async def test_manifest_and_links(authed, new_client):
    base = await addon_path(authed)
    r = await authed.get(f"{base}/manifest.json")
    assert r.headers["access-control-allow-origin"] == "*"
    m = r.json()
    assert [c["name"] for c in m["catalogs"]] == ["Watching", "Plan to Watch", "On Hold", "Completed", "Dropped"]
    # same link when asked again; a renewed link retires the old one
    assert await addon_path(authed) == base
    renewed = (await authed.post("/api/integrations/stremio/addon", params={"renew": "true"})).json()
    assert (await authed.get(f"{base}/manifest.json")).status_code == 404
    async with await new_client() as stranger:  # the link alone is enough: Stremio has no cookie
        assert (await stranger.get(renewed["manifest_url"].removeprefix("http://test"))).status_code == 200


async def test_lists_become_catalogs(authed, seeded, session):
    session.add_all([IdMap(anilist_id=1, kitsu_id=100), IdMap(anilist_id=2, imdb_id="tt200")])
    await session.commit()
    base = await addon_path(authed)
    entry = (await authed.post("/api/library", json={"anime_id": 1, "status": "watching"})).json()
    await authed.patch(f"/api/library/{entry['id']}", json={"progress": 3})
    await authed.post("/api/library", json={"anime_id": 2, "status": "plan_to_watch"})
    await authed.post("/api/library", json={"anime_id": 3, "status": "plan_to_watch"})  # no Stremio id
    watching = (await authed.get(f"{base}/catalog/anime/at-watching.json")).json()["metas"]
    assert [(m["id"], m["type"], m["name"]) for m in watching] == [("kitsu:100", "anime", "Alpha")]
    assert watching[0]["description"].startswith("Watched 3 of 12. Next: episode 4.")
    plan = (await authed.get(f"{base}/catalog/anime/at-plan_to_watch/skip=0.json")).json()["metas"]
    assert [(m["id"], m["type"]) for m in plan] == [("tt200", "series")]
    assert (await authed.get(f"{base}/catalog/anime/at-plan_to_watch/skip=100.json")).json()["metas"] == []


@respx.mock
async def test_episode_list_falls_back_to_our_catalog(authed, seeded, session):
    session.add(IdMap(anilist_id=1, kitsu_id=100))
    await session.commit()
    base = await addon_path(authed)
    respx.get("https://anime-kitsu.strem.fun/meta/anime/kitsu:100.json").respond(503)
    meta = (await authed.get(f"{base}/meta/anime/kitsu:100.json")).json()["meta"]
    assert meta["name"] == "Alpha" and [v["id"] for v in meta["videos"][:2]] == ["kitsu:100:1", "kitsu:100:2"]
    assert len(meta["videos"]) == 12


async def test_playback_shows_as_now_watching(authed, seeded, session):
    session.add(IdMap(anilist_id=1, kitsu_id=100))
    await session.commit()
    base = await addon_path(authed)
    assert (await authed.get("/api/now-playing")).json() is None
    r = await authed.get(f"{base}/subtitles/anime/kitsu:100:4/videoHash=abc&videoSize=1.json")
    assert r.json() == {"subtitles": []}
    now = (await authed.get("/api/now-playing")).json()
    assert (now["anime"]["id"], now["episode"], now["remaining_episodes"], now["remaining_kind"]) == (1, 4, 8, "season")
    assert now["position_s"] == 0 and not now["paused"]
    # a TV show that isn't anime is ignored
    await authed.get(f"{base}/subtitles/series/tt999:1:1.json")
    assert (await authed.get("/api/now-playing")).json()["episode"] == 4


async def test_saved_positions_move_the_seek_bar(authed, seeded, session):
    user_id = (await authed.get("/api/auth/me")).json()["id"]
    t0 = utcnow() - timedelta(minutes=3)
    await now_playing.observed(session, user_id, 1, 2, "kitsu:100:2", 300_000, 1_440_000, t0)
    np = await session.get(NowPlaying, user_id)
    assert (np.episode, np.position_s, np.duration_s, np.paused) == (2, 300, 1440, False)
    await now_playing.observed(session, user_id, 1, 2, "kitsu:100:2", 300_000, 1_440_000, t0 + timedelta(minutes=2))
    assert np.paused  # same position saved again, two minutes later
    est = now_playing.estimate(np, 1440, utcnow())
    assert est == 300
    # positions saved long ago are history, not "now"
    await now_playing.observed(session, user_id, 1, 5, "kitsu:100:5", 60_000, None, utcnow() - timedelta(hours=1))
    assert np.episode == 2


async def test_watchers_are_synced_every_minute(authed, seeded, session, monkeypatch):
    user_id = (await authed.get("/api/auth/me")).json()["id"]
    session.add(Integration(user_id=user_id, provider="stremio", encrypted_token="x",
                            last_sync_at=utcnow() - timedelta(minutes=2)))
    await session.commit()
    synced = []

    async def fake_sync(s, uid):
        synced.append(uid)
        return stremio_sync.SyncSummary()

    monkeypatch.setattr(stremio_sync, "sync_user", fake_sync)
    await worker.tick_stremio(session)
    assert synced == []  # synced two minutes ago and not watching anything
    session.add(NowPlaying(user_id=user_id, anime_id=1, episode=1, video_id="kitsu:1:1", source="addon"))
    await session.commit()
    await worker.tick_stremio(session)
    assert synced == [user_id]
