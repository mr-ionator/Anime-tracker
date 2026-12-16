import respx
from httpx import Response

from app.models import IdMap
from app.services import anilist

MAL = "https://api.myanimelist.net/v2"


def node(mal_id, title, mean, rank, **extra):
    return {"node": {"id": mal_id, "title": title, "mean": mean, "rank": rank, "media_type": "tv",
                     "status": "finished_airing", "start_season": {"year": 2023, "season": "fall"},
                     "main_picture": {"large": f"https://img/{mal_id}.jpg"}, "num_episodes": 28, **extra}}


@respx.mock
async def test_top_rated_from_mal(authed, seeded, session):
    session.add_all([IdMap(mal_id=52991, anilist_id=1), IdMap(mal_id=5114, anilist_id=2)])
    await session.commit()
    respx.post("https://graphql.anilist.co").mock(side_effect=AssertionError("should not need AniList"))
    route = respx.get(f"{MAL}/anime/ranking").respond(json={
        "data": [node(52991, "Sousou no Frieren", 9.3, 1), node(5114, "FMA: Brotherhood", 9.1, 2),
                 node(999, "Not on AniList", 9.0, 3, rating="rx")],
        "paging": {"next": "more"},
    })
    await authed.post("/api/library", json={"anime_id": 1, "status": "completed"})
    r = (await authed.get("/api/explore/search", params={"source": "mal", "sort": "score"})).json()
    assert route.calls.last.request.url.params["ranking_type"] == "all"
    assert route.calls.last.request.headers["X-MAL-CLIENT-ID"] == "test-mal-id"
    assert [(i["id"], i["mal_score"], i["rank"]) for i in r["items"]] == [(1, 9.3, 1), (2, 9.1, 2)]
    assert r["items"][0]["entry"]["status"] == "completed" and r["has_next"]
    # hide what's already in the library (cached page, no new request)
    r = (await authed.get("/api/explore/search", params={"source": "mal", "sort": "score", "hide_library": "true"})).json()
    assert [i["id"] for i in r["items"]] == [2] and route.call_count == 1


@respx.mock
async def test_mal_ids_missing_from_the_map_are_looked_up_once(authed, session):
    respx.get(f"{MAL}/anime/ranking").respond(json={"data": [node(40, "New show", 8.0, 9)], "paging": {}})
    al = respx.post("https://graphql.anilist.co").respond(json={"data": {"Page": {"media": [
        {"id": 400, "idMal": 40, "title": {"romaji": "New show"}, "coverImage": {}, "genres": [], "tags": []}]}}})
    r = (await authed.get("/api/explore/search", params={"source": "mal", "status": "RELEASING"})).json()
    assert [i["id"] for i in r["items"]] == [400] and al.call_count == 1
    assert (await authed.post("/api/library", json={"anime_id": 400})).status_code in (200, 201)


@respx.mock
async def test_mal_season_and_format_filters(authed):
    route = respx.get(f"{MAL}/anime/season/2024/spring").respond(json={"data": [
        node(1, "A", 8.0, 5, media_type="movie", start_season={"year": 2024, "season": "spring"}),
        node(2, "B", 7.0, 9, start_season={"year": 2024, "season": "spring"}),
        node(3, "C", 7.0, 9)], "paging": {}})
    respx.post("https://graphql.anilist.co").respond(json={"data": {"Page": {"media": [
        {"id": 11, "idMal": 1, "title": {}, "coverImage": {}}, {"id": 12, "idMal": 2, "title": {}, "coverImage": {}},
        {"id": 13, "idMal": 3, "title": {}, "coverImage": {}}]}}})
    r = (await authed.get("/api/explore/search", params={
        "source": "mal", "season": "SPRING", "year": 2024, "formats": "TV", "sort": "score"})).json()
    assert route.calls.last.request.url.params["sort"] == "anime_score"
    assert [i["id"] for i in r["items"]] == [12]  # the movie and the show from another season are left out


@respx.mock
async def test_filters_mal_cannot_do_use_anilist(authed, monkeypatch):
    async def fake_explore(variables):
        return {"page_info": {"hasNextPage": False, "currentPage": 1, "total": 0}, "media": []}

    monkeypatch.setattr(anilist, "explore", fake_explore)
    mal = respx.get(f"{MAL}/anime/ranking")
    r = (await authed.get("/api/explore/search", params={"source": "mal", "genres": "Action"})).json()
    assert "from AniList" in r["notice"] and not mal.called


async def test_short_search_returns_nothing(authed):
    r = (await authed.get("/api/explore/search", params={"source": "mal", "q": "ab"})).json()
    assert r["items"] == []
