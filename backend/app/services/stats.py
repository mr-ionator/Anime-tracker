"""Watch statistics computed from watch_log, bucketed in the user's own timezone."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Anime, User, UserAnime, WatchLog

RANGES = ("month", "30d", "year", "all", "custom")
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@dataclass
class LogRow:
    watched_at: datetime
    minutes: float
    anime_id: int
    source: str = ""


@dataclass
class EntryRow:
    anime_id: int
    status: str
    score: float | None
    started_at: datetime | None
    completed_at: datetime | None
    format: str | None
    genres: list
    studios: list


def get_tz(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def resolve_range(key: str, tz: ZoneInfo, now: datetime, start: date | None = None, end: date | None = None):
    """Return (start_utc | None, end_utc) for a range key, using local calendar boundaries."""
    local_now = now.astimezone(tz)

    def at_midnight(d: date) -> datetime:
        return datetime.combine(d, time.min, tzinfo=tz).astimezone(timezone.utc)

    if key == "month":
        return at_midnight(local_now.date().replace(day=1)), now
    if key == "30d":
        return now - timedelta(days=30), now
    if key == "year":
        return at_midnight(local_now.date().replace(month=1, day=1)), now
    if key == "custom" and start:
        end_d = end or local_now.date()
        return at_midnight(start), at_midnight(end_d + timedelta(days=1))
    return None, now


def _in(dt: datetime | None, start: datetime | None, end: datetime) -> bool:
    return dt is not None and (start is None or dt >= start) and dt < end + timedelta(microseconds=1)


def _tiles(logs: list[LogRow], entries: list[EntryRow], start: datetime | None, end: datetime) -> dict:
    sel = [lg for lg in logs if _in(lg.watched_at, start, end)]
    return {
        "episodes": len(sel),
        "hours": round(sum(lg.minutes for lg in sel) / 60, 1),
        # All-time counts include entries with no known date (e.g. imported ones).
        "completed": sum(
            1 for e in entries if e.status == "completed" and (start is None or _in(e.completed_at, start, end))
        ),
        "started": sum(
            1 for e in entries
            if (start is None and e.status != "plan_to_watch") or _in(e.started_at, start, end)
        ),
        "anime_watched": len({lg.anime_id for lg in sel}),
    }


def _month_add(d: date, months: int) -> date:
    m = d.month - 1 + months
    return date(d.year + m // 12, m % 12 + 1, 1)


def aggregate(
    logs: list[LogRow],
    entries: list[EntryRow],
    tz: ZoneInfo,
    now: datetime,
    range_key: str = "month",
    start: date | None = None,
    end: date | None = None,
) -> dict:
    r_start, r_end = resolve_range(range_key, tz, now, start, end)
    by_anime = {e.anime_id: e for e in entries}
    all_logs = logs
    # Backfilled episodes ("I watched this before") have no real date: count them all-time only.
    logs = [lg for lg in logs if lg.source != "backfill"]
    in_range = [lg for lg in logs if _in(lg.watched_at, r_start, r_end)]

    # Summary tiles
    summary = {
        "range": _tiles(logs, entries, r_start, r_end),
        "this_month": _tiles(logs, entries, *resolve_range("month", tz, now)),
        "this_year": _tiles(logs, entries, *resolve_range("year", tz, now)),
        "all_time": _tiles(all_logs, entries, None, now),
    }
    summary["all_time"]["in_library"] = len(entries)

    # Last 12 months
    local_today = now.astimezone(tz).date()
    first = _month_add(local_today.replace(day=1), -11)
    months = [_month_add(first, i) for i in range(12)]
    monthly = {m: {"episodes": 0, "minutes": 0.0} for m in months}
    for lg in logs:
        d = lg.watched_at.astimezone(tz).date().replace(day=1)
        if d in monthly:
            monthly[d]["episodes"] += 1
            monthly[d]["minutes"] += lg.minutes
    monthly_list = [
        {"month": m.strftime("%Y-%m"), "label": m.strftime("%b"), "episodes": v["episodes"], "hours": round(v["minutes"] / 60, 1)}
        for m, v in monthly.items()
    ]

    # Genres / studios by hours (range)
    genre_minutes: dict[str, float] = defaultdict(float)
    studio_minutes: dict[str, float] = defaultdict(float)
    for lg in in_range:
        e = by_anime.get(lg.anime_id)
        if not e:
            continue
        for g in e.genres or []:
            genre_minutes[g] += lg.minutes
        for s in (e.studios or [])[:1]:
            studio_minutes[s] += lg.minutes
    genres = sorted(({"name": k, "hours": round(v / 60, 1)} for k, v in genre_minutes.items()), key=lambda x: -x["hours"])
    studios = sorted(({"name": k, "hours": round(v / 60, 1)} for k, v in studio_minutes.items()), key=lambda x: -x["hours"])

    # Library distributions
    status_counts = Counter(e.status for e in entries)
    score_counts = Counter(int(round(e.score)) for e in entries if e.score)
    format_counts = Counter((e.format or "UNKNOWN") for e in entries if e.status != "plan_to_watch")

    # Highlights
    local_days = Counter(lg.watched_at.astimezone(tz).date() for lg in logs)
    streak = 0
    day = local_today if local_today in local_days else local_today - timedelta(days=1)
    while day in local_days:
        streak += 1
        day -= timedelta(days=1)
    best_streak = 0
    run = 0
    prev: date | None = None
    for d in sorted(local_days):
        run = run + 1 if prev and d - prev == timedelta(days=1) else 1
        best_streak = max(best_streak, run)
        prev = d
    range_days = Counter(lg.watched_at.astimezone(tz).date() for lg in in_range)
    binge = max(range_days.items(), key=lambda kv: kv[1]) if range_days else None
    weekday_counts = Counter(lg.watched_at.astimezone(tz).weekday() for lg in in_range)
    top_weekday = max(weekday_counts.items(), key=lambda kv: kv[1]) if weekday_counts else None
    mean_score = (
        round(sum(e.score for e in entries if e.score) / len([e for e in entries if e.score]), 2)
        if any(e.score for e in entries)
        else None
    )

    return {
        "range_key": range_key,
        "range_start": r_start.isoformat() if r_start else None,
        "range_end": r_end.isoformat(),
        "summary": summary,
        "monthly": monthly_list,
        "genres": genres[:12],
        "studios": studios[:8],
        "status_distribution": [{"status": s, "count": status_counts.get(s, 0)} for s in
                                ("watching", "completed", "plan_to_watch", "on_hold", "dropped")],
        "score_distribution": [{"score": s, "count": score_counts.get(s, 0)} for s in range(1, 11)],
        "format_distribution": [{"format": k, "count": v} for k, v in format_counts.most_common()],
        "weekday_distribution": [{"day": WEEKDAYS[i], "episodes": weekday_counts.get(i, 0)} for i in range(7)],
        "highlights": {
            "current_streak_days": streak,
            "best_streak_days": best_streak,
            "longest_binge": {"date": binge[0].isoformat(), "episodes": binge[1]} if binge else None,
            "top_weekday": {"day": WEEKDAYS[top_weekday[0]], "episodes": top_weekday[1]} if top_weekday else None,
            "mean_score": mean_score,
        },
    }


async def compute_stats(
    session: AsyncSession, user: User, now: datetime, range_key: str = "month",
    start: date | None = None, end: date | None = None,
) -> dict:
    logs = [
        LogRow(r.watched_at, r.minutes or 0, r.anime_id, r.source or "")
        for r in (
            await session.execute(
                select(WatchLog.watched_at, WatchLog.minutes, WatchLog.anime_id, WatchLog.source).where(WatchLog.user_id == user.id)
            )
        ).all()
    ]
    rows = (
        await session.execute(
            select(UserAnime, Anime.format, Anime.genres, Anime.studios)
            .join(Anime, Anime.id == UserAnime.anime_id)
            .where(UserAnime.user_id == user.id)
        )
    ).all()
    entries = [
        EntryRow(ua.anime_id, ua.status, ua.score, ua.started_at, ua.completed_at, fmt, genres or [], studios or [])
        for ua, fmt, genres, studios in rows
    ]
    # Library anime that the user watched but later removed still count in time stats, without genres.
    return aggregate(logs, entries, get_tz(user.timezone), now, range_key if range_key in RANGES else "month", start, end)
