"""Content + community recommendations for the home screen.

Explainable on purpose: every card carries a reason. The ranking is a pure function (`rank_candidates`)
so it can later be swapped for a collaborative-filtering model trained on cross-user data.
"""

import logging
import math
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import utcnow
from app.models import Anime, AnimeRelation, RecCache, RecDismissal, User, UserAnime
from app.schemas import anime_to_dict
from app.services import anilist
from app.services.cache import cached
from app.services.progress import display_title

log = logging.getLogger(__name__)

STATUS_WEIGHT = {"completed": 1.0, "watching": 0.85, "on_hold": 0.3, "plan_to_watch": 0.15, "dropped": -0.7}
WEIGHTS = {"rec": 0.45, "taste": 0.35, "quality": 0.12, "popularity": 0.08}
RELATIONS_MAX_AGE = timedelta(days=7)
EXCLUDED_FORMATS = {"MUSIC"}


@dataclass
class Taste:
    genres: dict[str, float] = field(default_factory=dict)
    tags: dict[str, float] = field(default_factory=dict)


@dataclass
class Candidate:
    anime: Anime
    rec_votes: float = 0.0
    seeds: dict[str, float] = field(default_factory=dict)  # seed title -> contribution
    origin: str = "community"  # community | trending | seasonal


def entry_weight(entry: UserAnime, now: datetime) -> float:
    w = STATUS_WEIGHT.get(entry.status, 0.2)
    if entry.score:
        if entry.score <= 4 and w > 0:
            w = -0.3
        else:
            w *= entry.score / 7.0
    when = entry.last_watched_at or entry.completed_at or entry.updated_at or now
    days = max(0.0, (now - when).total_seconds() / 86400)
    return w * max(0.35, math.exp(-days / 540))


def build_taste(entries: list[UserAnime], dismissed: list[Anime], now: datetime) -> Taste:
    genres: dict[str, float] = defaultdict(float)
    tags: dict[str, float] = defaultdict(float)
    for e in entries:
        w = entry_weight(e, now)
        for g in e.anime.genres or []:
            genres[g] += w
        for t in e.anime.tags or []:
            tags[t["name"]] += w * (t.get("rank") or 0) / 100
    for a in dismissed:
        for g in a.genres or []:
            genres[g] -= 0.25

    def norm(d: dict[str, float]) -> dict[str, float]:
        top = max((abs(v) for v in d.values()), default=0)
        return {k: v / top for k, v in d.items()} if top else {}

    return Taste(norm(genres), norm(tags))


def taste_similarity(anime: Anime, taste: Taste) -> float:
    gs = anime.genres or []
    g = sum(taste.genres.get(x, 0.0) for x in gs) / math.sqrt(len(gs)) if gs else 0.0
    ts = anime.tags or []
    t = sum(taste.tags.get(x["name"], 0.0) * (x.get("rank") or 0) / 100 for x in ts) / max(1, math.sqrt(len(ts)))
    return max(-1.0, min(1.0, 0.7 * g + 0.3 * t))


def _reason(c: Candidate, taste: Taste, sim: float) -> str:
    if c.seeds:
        seed = max(c.seeds.items(), key=lambda kv: kv[1])[0]
        return f"Because you watched {seed}"
    if sim > 0.25:
        liked = sorted((g for g in (c.anime.genres or []) if taste.genres.get(g, 0) > 0),
                       key=lambda g: -taste.genres[g])[:2]
        if liked:
            return f"Matches your taste for {' & '.join(liked)}"
    return "Popular this season" if c.origin == "seasonal" else "Trending now"


def rank_candidates(
    candidates: dict[int, Candidate], taste: Taste, exclude_ids: set[int], limit: int = 24
) -> list[dict]:
    scored = []
    for aid, c in candidates.items():
        a = c.anime
        if aid in exclude_ids or (a.format or "") in EXCLUDED_FORMATS:
            continue
        sim = taste_similarity(a, taste)
        rec = 1 - math.exp(-c.rec_votes)
        quality = (a.average_score or 60) / 100
        pop = min(1.0, math.log1p(a.popularity or 0) / math.log1p(500_000))
        score = WEIGHTS["rec"] * rec + WEIGHTS["taste"] * sim + WEIGHTS["quality"] * quality + WEIGHTS["popularity"] * pop
        scored.append((score, sim, c))
    scored.sort(key=lambda x: -x[0])

    # Diversify: soften runs of the same primary genre.
    out: list[dict] = []
    genre_seen: dict[str, int] = defaultdict(int)
    pool = list(scored)
    while pool and len(out) < limit:
        best_i, best_val = 0, -1e9
        for i, (score, _sim, c) in enumerate(pool[:60]):
            primary = (c.anime.genres or ["?"])[0]
            val = score * (0.9 ** genre_seen[primary])
            if val > best_val:
                best_i, best_val = i, val
        score, sim, c = pool.pop(best_i)
        genre_seen[(c.anime.genres or ["?"])[0]] += 1
        out.append({"anime_id": c.anime.id, "score": round(score, 4), "reason": _reason(c, taste, sim)})
    return out


async def _section_media(session: AsyncSession, key: str, variables: dict) -> list[dict]:
    async def produce():
        return (await anilist.explore(variables))["media"]

    try:
        return await cached(session, f"rec-source:{key}", 6 * 3600, produce)
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not load %s: %s", key, exc)
        return []


async def compute(session: AsyncSession, user: User, max_fetch: int = 25) -> dict:
    now = utcnow()
    entries = (await session.scalars(select(UserAnime).where(UserAnime.user_id == user.id))).all()
    dismissed_ids = set((await session.scalars(select(RecDismissal.anime_id).where(RecDismissal.user_id == user.id))).all())
    library_ids = {e.anime_id for e in entries}
    dismissed = (await session.scalars(select(Anime).where(Anime.id.in_(dismissed_ids)))).all() if dismissed_ids else []
    taste = build_taste(list(entries), list(dismissed), now)

    # Seeds: what the user liked most / most recently.
    watched = [e for e in entries if e.status in ("completed", "watching", "on_hold")]
    watched.sort(key=lambda e: entry_weight(e, now), reverse=True)
    seeds = [e for e in watched if entry_weight(e, now) > 0][:15]
    # Fetch relations for seeds and for recently-finished shows (for "continue the story").
    recent = sorted(watched, key=lambda e: e.last_watched_at or e.updated_at or now, reverse=True)[:25]
    fetched = 0
    for e in list(dict.fromkeys(seeds + recent)):
        a = e.anime
        if a.relations_fetched_at is None or now - a.relations_fetched_at > RELATIONS_MAX_AGE:
            if fetched >= max_fetch:
                continue
            try:
                await anilist.refresh_relations(session, a.id)
                fetched += 1
            except Exception as exc:  # noqa: BLE001
                log.warning("relations fetch failed for %s: %s", a.id, exc)
    await session.flush()

    rel_source_ids = {e.anime_id for e in seeds} | {e.anime_id for e in recent}
    rels = (
        await session.execute(
            select(AnimeRelation, Anime)
            .join(Anime, Anime.id == AnimeRelation.related_id)
            .where(AnimeRelation.anime_id.in_(rel_source_ids))
        )
    ).all() if rel_source_ids else []

    by_id = {e.anime_id: e for e in entries}
    seed_weight = {e.anime_id: entry_weight(e, now) for e in seeds}
    candidates: dict[int, Candidate] = {}
    story: list[dict] = []
    story_seen: set[int] = set()
    for rel, anime in rels:
        src = by_id.get(rel.anime_id)
        if src is None:
            continue
        if rel.kind == "RECOMMENDATION" and rel.anime_id in seed_weight:
            c = candidates.setdefault(anime.id, Candidate(anime))
            contribution = seed_weight[rel.anime_id] * math.log1p(rel.rating) / math.log1p(300)
            c.rec_votes += contribution
            title = display_title(src.anime)
            c.seeds[title] = c.seeds.get(title, 0) + contribution
        elif rel.kind in ("SEQUEL", "PREQUEL") and src.status in ("completed", "watching"):
            if anime.id in library_ids or anime.id in dismissed_ids or anime.id in story_seen:
                continue
            if rel.kind == "SEQUEL" and src.status != "completed":
                continue
            if (anime.format or "") in EXCLUDED_FORMATS:
                continue
            story_seen.add(anime.id)
            label = "Sequel to" if rel.kind == "SEQUEL" else "Prequel to"
            story.append({"anime_id": anime.id, "reason": f"{label} {display_title(src.anime)}",
                          "kind": rel.kind.lower(), "score": 1.0 if rel.kind == "SEQUEL" else 0.8})

    # Fresh titles so new users (and well-read ones) still get suggestions.
    season, year = anilist.current_season(now)
    trending = await _section_media(session, "trending", {"page": 1, "perPage": 40, "sort": ["TRENDING_DESC"]})
    seasonal = await _section_media(
        session, f"season:{season}:{year}",
        {"page": 1, "perPage": 40, "season": season, "seasonYear": year, "sort": ["POPULARITY_DESC"]},
    )
    catalog = await anilist.upsert_media(session, trending + seasonal)
    for origin, medias in (("trending", trending), ("seasonal", seasonal)):
        for m in medias:
            if m["id"] not in candidates and m["id"] in catalog:
                candidates[m["id"]] = Candidate(catalog[m["id"]], origin=origin)

    exclude = library_ids | dismissed_ids
    recs = rank_candidates(candidates, taste, exclude)
    story.sort(key=lambda s: -s["score"])
    ids = [r["anime_id"] for r in recs] + [s["anime_id"] for s in story]
    animes = {a.id: a for a in (await session.scalars(select(Anime).where(Anime.id.in_(ids)))).all()} if ids else {}

    def card(item: dict) -> dict | None:
        a = animes.get(item["anime_id"])
        return {**item, "anime": anime_to_dict(a)} if a else None

    payload = {
        "recommendations": [c for c in map(card, recs) if c],
        "continue_story": [c for c in map(card, story[:12]) if c],
        "top_genres": sorted(((g, round(w, 2)) for g, w in taste.genres.items() if w > 0), key=lambda x: -x[1])[:6],
        "computed_at": now.isoformat(),
    }
    row = await session.get(RecCache, user.id)
    if row is None:
        row = RecCache(user_id=user.id)
        session.add(row)
    row.payload = payload
    row.stale = False
    row.computed_at = now
    await session.commit()
    return payload


async def get_cached(session: AsyncSession, user: User) -> tuple[dict | None, bool]:
    row = await session.get(RecCache, user.id)
    if row is None or not row.payload:
        return None, True
    return row.payload, row.stale
