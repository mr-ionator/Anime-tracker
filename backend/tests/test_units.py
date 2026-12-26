from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from app.services.anilist import build_explore_variables, current_season, next_season, user_now
from app.services.matching import parse_id_map
from app.services.recommend import Candidate, Taste, rank_candidates
from app.services.stats import EntryRow, LogRow, aggregate
from app.services.stremio import is_watched, parse_video_id, watch_ratio
from app.services.stremio_sync import progress_target
from tests.conftest import make_anime

# ---------------------------------------------------------------- stremio parsing


def test_parse_kitsu_episode():
    p = parse_video_id("kitsu:1376", "kitsu:1376:12")
    assert (p.provider, p.base_id, p.season, p.episode) == ("kitsu", "1376", None, 12)


def test_parse_kitsu_movie_defaults_to_episode_1():
    p = parse_video_id("kitsu:99", "kitsu:99")
    assert (p.provider, p.episode) == ("kitsu", 1)


def test_parse_imdb_series_and_movie():
    s = parse_video_id("tt0388629", "tt0388629:2:5")
    assert (s.provider, s.base_id, s.season, s.episode) == ("imdb", "tt0388629", 2, 5)
    m = parse_video_id("tt0245429", None)
    assert (m.provider, m.season, m.episode) == ("imdb", None, 1)


def test_parse_mal_with_season_and_unknown():
    p = parse_video_id("mal:5114", "mal:5114:1:3")
    assert (p.provider, p.season, p.episode) == ("mal", 1, 3)
    assert parse_video_id("yt_id:abc", "yt_id:abc:1").provider == "unknown"


def test_watch_threshold():
    assert watch_ratio({"timeOffset": 0, "duration": 0}) == 0
    assert not is_watched({"timeOffset": 600_000, "duration": 1_440_000}, 0.85)
    assert is_watched({"timeOffset": 1_300_000, "duration": 1_440_000}, 0.85)
    assert is_watched({"flaggedWatched": 1, "timeOffset": 0, "duration": 0}, 0.85)


def test_progress_target():
    assert progress_target(5, watched_now=False) == 4  # on ep 5 => 1..4 done
    assert progress_target(5, watched_now=True) == 5
    assert progress_target(1, watched_now=False) == 0


def test_parse_id_map_handles_shapes():
    rows = parse_id_map([
        {"anilist_id": 21, "mal_id": 21, "kitsu_id": 12, "imdb_id": "tt0388629", "thetvdb_id": 81797,
         "season": {"tvdb": 1}, "type": "TV"},
        {"anilist_id": 5, "imdb_id": ["tt1", "tt2"], "season": 2},
        {"type": "TV"},  # no ids -> dropped
    ])
    assert len(rows) == 2
    assert rows[0]["kitsu_id"] == 12 and rows[0]["tvdb_season"] == 1
    assert rows[1]["imdb_id"] == "tt1" and rows[1]["tvdb_season"] == 2


# ---------------------------------------------------------------- explore variables


def test_explore_variables_defaults_and_filters():
    v = build_explore_variables(genres=["Action"], formats=["TV", "BOGUS"], min_score=70, max_episodes=12,
                                season="spring", year=2024)
    assert v["sort"] == ["POPULARITY_DESC"]
    assert v["genre_in"] == ["Action"]
    assert v["format_in"] == ["TV"]
    assert v["averageScore_greater"] == 69
    assert v["episodes_lesser"] == 13
    assert v["season"] == "SPRING" and v["seasonYear"] == 2024
    assert "search" not in v


def test_explore_variables_search_sorts_by_relevance():
    v = build_explore_variables(search="frieren")
    assert v["sort"] == ["SEARCH_MATCH", "POPULARITY_DESC"]
    assert build_explore_variables(sort="relevance")["sort"] == ["POPULARITY_DESC"]
    assert build_explore_variables(per_page=500)["perPage"] == 50


# Anime seasons are calendar quarters (when shows premiere), not weather seasons.
SEASON_OF_MONTH = {1: "WINTER", 2: "WINTER", 3: "WINTER", 4: "SPRING", 5: "SPRING", 6: "SPRING",
                   7: "SUMMER", 8: "SUMMER", 9: "SUMMER", 10: "FALL", 11: "FALL", 12: "FALL"}
NEXT = {"WINTER": "SPRING", "SPRING": "SUMMER", "SUMMER": "FALL", "FALL": "WINTER"}


def test_every_month_is_in_the_right_season():
    for month, season in SEASON_OF_MONTH.items():
        for day in (1, 15, 28):
            when = datetime(2026, month, day, 12, tzinfo=timezone.utc)
            assert current_season(when) == (season, 2026), when
            next_year = 2027 if season == "FALL" else 2026
            assert next_season(when) == (NEXT[season], next_year), when


def test_december_is_still_fall():
    late_dec = datetime(2026, 12, 31, 23, 59, tzinfo=timezone.utc)
    assert current_season(late_dec) == ("FALL", 2026)
    assert next_season(late_dec) == ("WINTER", 2027)
    assert current_season(datetime(2027, 1, 1, tzinfo=timezone.utc)) == ("WINTER", 2027)
    assert next_season(datetime(2027, 1, 1, tzinfo=timezone.utc)) == ("SPRING", 2027)


def test_season_changes_at_the_users_midnight():
    from zoneinfo import ZoneInfo
    utc_new_year_eve = datetime(2026, 12, 31, 20, 0, tzinfo=timezone.utc)
    assert current_season(utc_new_year_eve.astimezone(ZoneInfo("Asia/Tokyo"))) == ("WINTER", 2027)  # already Jan 1
    assert current_season(utc_new_year_eve.astimezone(ZoneInfo("America/New_York"))) == ("FALL", 2026)
    assert user_now("Not/AZone").tzinfo is not None  # bad timezone: falls back to UTC


# ---------------------------------------------------------------- stats


def _dt(y, m, d, h=20):
    return datetime(y, m, d, h, tzinfo=timezone.utc)


def test_stats_aggregation():
    now = _dt(2026, 12, 9, 22)
    logs = [
        LogRow(_dt(2026, 12, 9), 24, 1),
        LogRow(_dt(2026, 12, 8), 24, 1),
        LogRow(_dt(2026, 12, 8), 24, 1),
        LogRow(_dt(2026, 12, 7), 24, 2),
        LogRow(_dt(2026, 11, 30), 60, 2),  # previous month
        LogRow(_dt(2025, 6, 1), 24, 2),  # older than 12 months
    ]
    entries = [
        EntryRow(1, "watching", 9, _dt(2026, 12, 7), None, "TV", ["Action"], ["MAPPA"]),
        EntryRow(2, "completed", 7, _dt(2025, 5, 1), _dt(2026, 12, 7), "TV", ["Comedy"], ["Bones"]),
    ]
    s = aggregate(logs, entries, ZoneInfo("UTC"), now, "month")
    month = s["summary"]["this_month"]
    assert month["episodes"] == 4
    assert month["hours"] == 1.6
    assert month["completed"] == 1 and month["started"] == 1
    assert s["summary"]["all_time"]["episodes"] == 6
    assert s["monthly"][-1] == {"month": "2026-12", "label": "Dec", "episodes": 4, "hours": 1.6}
    assert s["monthly"][-2]["episodes"] == 1 and len(s["monthly"]) == 12
    assert s["highlights"]["current_streak_days"] == 3
    assert s["highlights"]["longest_binge"] == {"date": "2026-12-08", "episodes": 2}
    assert s["genres"][0]["name"] == "Action"
    assert s["highlights"]["mean_score"] == 8.0


def test_stats_respect_timezone_month_boundary():
    # 2026-12-01 03:00 UTC is still Nov 30 in New York.
    logs = [LogRow(datetime(2026, 12, 1, 3, tzinfo=timezone.utc), 24, 1)]
    now = _dt(2026, 12, 9)
    ny = aggregate(logs, [], ZoneInfo("America/New_York"), now, "month")
    utc = aggregate(logs, [], ZoneInfo("UTC"), now, "month")
    assert ny["summary"]["this_month"]["episodes"] == 0
    assert utc["summary"]["this_month"]["episodes"] == 1


def test_stats_custom_range():
    logs = [LogRow(_dt(2026, 3, 5), 30, 1), LogRow(_dt(2026, 3, 20), 30, 1)]
    s = aggregate(logs, [], ZoneInfo("UTC"), _dt(2026, 12, 9), "custom", date(2026, 3, 1), date(2026, 3, 10))
    assert s["summary"]["range"]["episodes"] == 1


# ---------------------------------------------------------------- recommendations


def test_rank_excludes_library_and_prefers_votes_and_taste():
    a = make_anime(10, "Liked-alike", genres=["Action"])
    b = make_anime(11, "Off-taste", genres=["Romance"], average_score=90, popularity=400000)
    c = make_anime(12, "In library", genres=["Action"])
    cands = {
        10: Candidate(a, rec_votes=1.2, seeds={"Alpha": 1.2}),
        11: Candidate(b, origin="trending"),
        12: Candidate(c, rec_votes=3.0, seeds={"Alpha": 3.0}),
    }
    taste = Taste(genres={"Action": 1.0, "Romance": -0.5})
    out = rank_candidates(cands, taste, exclude_ids={12})
    assert [r["anime_id"] for r in out] == [10, 11]
    assert out[0]["reason"] == "Because you watched Alpha"
    assert out[1]["reason"] == "Trending now"


def test_rank_diversifies_genres():
    cands = {}
    for i in range(6):
        cands[i] = Candidate(make_anime(100 + i, f"A{i}", genres=["Action"]), rec_votes=1.0 - i * 0.01)
    cands[50] = Candidate(make_anime(150, "Different", genres=["Mystery"]), rec_votes=0.9)
    out = rank_candidates(cands, Taste(genres={"Action": 1.0, "Mystery": 0.6}), set(), limit=4)
    assert 150 in [r["anime_id"] for r in out]
