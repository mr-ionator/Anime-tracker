from datetime import datetime, time, timezone

from fastapi import APIRouter, HTTPException
from sqlalchemy import delete, func, or_, select

from app.api.deps import DB, CurrentUser
from app.models import Anime, ListItem, UserAnime, UserList
from app.schemas import (
    BulkAdd,
    EntryCreate,
    EntryUpdate,
    ListCreate,
    ListItemsIn,
    ListReorder,
    ListUpdate,
    entry_to_dict,
)
from app.services import anilist
from app.services.progress import (
    after_change,
    apply_status_dates,
    display_title,
    get_or_create_entry,
    log_event,
    set_progress,
    set_status,
)

router = APIRouter(prefix="/api", tags=["library"])

SORTS = {
    "updated": UserAnime.updated_at.desc(),
    "last_watched": UserAnime.last_watched_at.desc().nulls_last(),
    "added": UserAnime.created_at.desc(),
    "score": UserAnime.score.desc().nulls_last(),
    "progress": UserAnime.progress.desc(),
    "title": func.coalesce(Anime.title_english, Anime.title_romaji).asc(),
}


async def list_ids_for(session: DB, entry_ids: list[int]) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {i: [] for i in entry_ids}
    if not entry_ids:
        return out
    rows = await session.execute(
        select(ListItem.user_anime_id, ListItem.list_id).where(ListItem.user_anime_id.in_(entry_ids))
    )
    for ua_id, list_id in rows.all():
        out[ua_id].append(list_id)
    return out


async def _owned_list_ids(session: DB, user_id: int, ids: list[int]) -> list[int]:
    if not ids:
        return []
    return list(
        (await session.scalars(select(UserList.id).where(UserList.user_id == user_id, UserList.id.in_(ids)))).all()
    )


async def _set_lists(session: DB, user_id: int, entry: UserAnime, list_ids: list[int], replace: bool) -> None:
    owned = set(await _owned_list_ids(session, user_id, list_ids))
    current = set((await session.scalars(select(ListItem.list_id).where(ListItem.user_anime_id == entry.id))).all())
    if replace:
        to_remove = current - owned
        if to_remove:
            await session.execute(
                delete(ListItem).where(ListItem.user_anime_id == entry.id, ListItem.list_id.in_(to_remove))
            )
    for lid in owned - current:
        session.add(ListItem(list_id=lid, user_anime_id=entry.id))


async def _get_entry(session: DB, user_id: int, entry_id: int) -> UserAnime:
    entry = await session.get(UserAnime, entry_id)
    if entry is None or entry.user_id != user_id:
        raise HTTPException(404, "Entry not found")
    return entry


async def _serialize(session: DB, entry: UserAnime) -> dict:
    ids = await list_ids_for(session, [entry.id])
    return entry_to_dict(entry, ids[entry.id])


# ---------------------------------------------------------------- library


@router.get("/library")
async def get_library(
    user: CurrentUser,
    session: DB,
    status: str | None = None,
    list_id: int | None = None,
    q: str | None = None,
    sort: str = "updated",
):
    stmt = select(UserAnime).join(Anime, Anime.id == UserAnime.anime_id).where(UserAnime.user_id == user.id)
    if status:
        stmt = stmt.where(UserAnime.status == status)
    if list_id:
        stmt = stmt.join(ListItem, ListItem.user_anime_id == UserAnime.id).where(ListItem.list_id == list_id)
    if q:
        like = f"%{q.strip()}%"
        stmt = stmt.where(or_(Anime.title_english.ilike(like), Anime.title_romaji.ilike(like),
                              Anime.title_native.ilike(like)))
    stmt = stmt.order_by(SORTS.get(sort, SORTS["updated"]), UserAnime.id.desc())
    entries = (await session.scalars(stmt)).unique().all()
    ids = await list_ids_for(session, [e.id for e in entries])
    counts = dict(
        (await session.execute(
            select(UserAnime.status, func.count()).where(UserAnime.user_id == user.id).group_by(UserAnime.status)
        )).all()
    )
    return {"entries": [entry_to_dict(e, ids[e.id]) for e in entries], "counts": counts}


@router.post("/library", status_code=201)
async def add_entry(body: EntryCreate, user: CurrentUser, session: DB):
    catalog = await anilist.ensure_anime(session, [body.anime_id])
    if body.anime_id not in catalog:
        raise HTTPException(404, "Anime not found on AniList")
    entry, created = await get_or_create_entry(session, user.id, body.anime_id, status=body.status)
    if created:
        apply_status_dates(entry, body.status, datetime.now(timezone.utc))
        await log_event(session, user.id, "added", "manual", f"Added {display_title(entry.anime)} to {body.status}",
                        entry.anime_id)
        if body.status == "completed" and entry.anime.episodes:
            # Added as already watched: fill episodes as backfill (all-time stats only), no extra events.
            await set_progress(session, user, entry, entry.anime.episodes, source="backfill", push=False, events=False)
            entry.status = "completed"
            apply_status_dates(entry, "completed", datetime.now(timezone.utc))
    elif body.status != entry.status:
        await set_status(session, user, entry, body.status)
    if body.progress is not None:
        await set_progress(session, user, entry, body.progress, source="manual")
    if body.score is not None:
        entry.score = body.score or None
    await _set_lists(session, user.id, entry, body.list_ids, replace=False)
    await after_change(session, entry)
    await session.commit()
    return await _serialize(session, entry)


@router.post("/library/bulk")
async def bulk_add(body: BulkAdd, user: CurrentUser, session: DB):
    catalog = await anilist.ensure_anime(session, body.anime_ids)
    added = 0
    for aid in body.anime_ids:
        if aid not in catalog:
            continue
        entry, created = await get_or_create_entry(session, user.id, aid, status=body.status or "plan_to_watch")
        if created:
            added += 1
            apply_status_dates(entry, entry.status, datetime.now(timezone.utc))
        elif body.status and body.status != entry.status:
            await set_status(session, user, entry, body.status)
        await _set_lists(session, user.id, entry, body.list_ids, replace=False)
        await after_change(session, entry)
    if added:
        await log_event(session, user.id, "added", "manual", f"Added {added} anime in bulk")
    await session.commit()
    return {"added": added, "updated": len(body.anime_ids) - added}


@router.get("/library/by-anime/{anime_id}")
async def entry_by_anime(anime_id: int, user: CurrentUser, session: DB):
    entry = await session.scalar(
        select(UserAnime).where(UserAnime.user_id == user.id, UserAnime.anime_id == anime_id)
    )
    if entry is None:
        raise HTTPException(404, "Not in library")
    return await _serialize(session, entry)


@router.get("/library/{entry_id}")
async def get_entry(entry_id: int, user: CurrentUser, session: DB):
    return await _serialize(session, await _get_entry(session, user.id, entry_id))


@router.patch("/library/{entry_id}")
async def update_entry(entry_id: int, body: EntryUpdate, user: CurrentUser, session: DB):
    entry = await _get_entry(session, user.id, entry_id)
    if body.progress is not None:
        await set_progress(session, user, entry, body.progress, source="manual")
    if body.status is not None:
        await set_status(session, user, entry, body.status)
    if body.clear_score:
        entry.score = None
    elif body.score is not None:
        entry.score = body.score or None
    if body.notes is not None:
        entry.notes = body.notes or None
    if body.started_at is not None:
        entry.started_at = datetime.combine(body.started_at, time(12), tzinfo=timezone.utc)
    if body.completed_at is not None:
        entry.completed_at = datetime.combine(body.completed_at, time(12), tzinfo=timezone.utc)
    if body.list_ids is not None:
        await _set_lists(session, user.id, entry, body.list_ids, replace=True)
    entry.updated_at = datetime.now(timezone.utc)
    await after_change(session, entry)
    await session.commit()
    return await _serialize(session, entry)


@router.post("/library/{entry_id}/increment")
async def increment(entry_id: int, user: CurrentUser, session: DB):
    entry = await _get_entry(session, user.id, entry_id)
    await set_progress(session, user, entry, entry.progress + 1, source="manual")
    await session.commit()
    return await _serialize(session, entry)


@router.delete("/library/{entry_id}", status_code=204)
async def delete_entry(entry_id: int, user: CurrentUser, session: DB):
    entry = await _get_entry(session, user.id, entry_id)
    await log_event(session, user.id, "removed", "manual", f"Removed {display_title(entry.anime)}", entry.anime_id)
    await session.delete(entry)
    await after_change(session, entry, push=False)
    await session.commit()


# ---------------------------------------------------------------- custom lists


@router.get("/lists")
async def get_lists(user: CurrentUser, session: DB):
    rows = (
        await session.execute(
            select(UserList, func.count(ListItem.user_anime_id))
            .outerjoin(ListItem, ListItem.list_id == UserList.id)
            .where(UserList.user_id == user.id)
            .group_by(UserList.id)
            .order_by(UserList.position, UserList.id)
        )
    ).all()
    return [{"id": lst.id, "name": lst.name, "color": lst.color, "position": lst.position, "count": n}
            for lst, n in rows]


@router.post("/lists", status_code=201)
async def create_list(body: ListCreate, user: CurrentUser, session: DB):
    name = body.name.strip()
    if await session.scalar(select(UserList).where(UserList.user_id == user.id, UserList.name == name)):
        raise HTTPException(409, "You already have a list with that name")
    pos = (await session.scalar(select(func.max(UserList.position)).where(UserList.user_id == user.id))) or 0
    lst = UserList(user_id=user.id, name=name, color=body.color, position=pos + 1)
    session.add(lst)
    await session.commit()
    return {"id": lst.id, "name": lst.name, "color": lst.color, "position": lst.position, "count": 0}


async def _get_list(session: DB, user_id: int, list_id: int) -> UserList:
    lst = await session.get(UserList, list_id)
    if lst is None or lst.user_id != user_id:
        raise HTTPException(404, "List not found")
    return lst


@router.patch("/lists/{list_id}")
async def update_list(list_id: int, body: ListUpdate, user: CurrentUser, session: DB):
    lst = await _get_list(session, user.id, list_id)
    if body.name:
        name = body.name.strip()
        clash = await session.scalar(
            select(UserList).where(UserList.user_id == user.id, UserList.name == name, UserList.id != list_id)
        )
        if clash:
            raise HTTPException(409, "You already have a list with that name")
        lst.name = name
    if body.color:
        lst.color = body.color
    await session.commit()
    return {"id": lst.id, "name": lst.name, "color": lst.color, "position": lst.position}


@router.delete("/lists/{list_id}", status_code=204)
async def delete_list(list_id: int, user: CurrentUser, session: DB):
    lst = await _get_list(session, user.id, list_id)
    await session.execute(delete(ListItem).where(ListItem.list_id == list_id))
    await session.delete(lst)
    await session.commit()


@router.post("/lists/reorder")
async def reorder_lists(body: ListReorder, user: CurrentUser, session: DB):
    lists = {lst.id: lst for lst in (await session.scalars(select(UserList).where(UserList.user_id == user.id))).all()}
    for pos, lid in enumerate(body.ids):
        if lid in lists:
            lists[lid].position = pos
    await session.commit()
    return {"ok": True}


@router.post("/lists/{list_id}/items")
async def add_list_items(list_id: int, body: ListItemsIn, user: CurrentUser, session: DB):
    await _get_list(session, user.id, list_id)
    entries = (
        await session.scalars(select(UserAnime).where(UserAnime.user_id == user.id, UserAnime.id.in_(body.entry_ids)))
    ).all()
    for e in entries:
        await _set_lists(session, user.id, e, [list_id], replace=False)
    await session.commit()
    return {"added": len(entries)}


@router.delete("/lists/{list_id}/items/{entry_id}", status_code=204)
async def remove_list_item(list_id: int, entry_id: int, user: CurrentUser, session: DB):
    await _get_list(session, user.id, list_id)
    await session.execute(delete(ListItem).where(ListItem.list_id == list_id, ListItem.user_anime_id == entry_id))
    await session.commit()
