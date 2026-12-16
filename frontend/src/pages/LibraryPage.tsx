import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { LayoutGrid, List as ListIcon, Plus, Search, Star } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { STATUSES, statusLabel, type Entry } from "../api/types";
import AnimeCard, { CardGrid, Empty, Poster } from "../components/AnimeCard";
import EntryEditor from "../components/EntryEditor";
import Modal from "../components/Modal";
import { useIncrement, useLists } from "../hooks/queries";
import { formatLabel, timeAgo } from "../lib/format";

const SORTS = [
  ["updated", "Recently updated"],
  ["last_watched", "Recently watched"],
  ["added", "Recently added"],
  ["score", "Your score"],
  ["progress", "Progress"],
  ["title", "Title"],
] as const;

export default function LibraryPage() {
  const [sp, setSp] = useSearchParams();
  const status = sp.get("status") ?? "";
  const listId = sp.get("list") ? Number(sp.get("list")) : undefined;
  const sort = sp.get("sort") ?? "updated";
  const [q, setQ] = useState("");
  const [view, setView] = useState<"grid" | "list">(() => (localStorage.getItem("libraryView") as "grid" | "list") || "list");
  const [editing, setEditing] = useState<Entry | null>(null);
  const lists = useLists();
  const inc = useIncrement();

  const lib = useQuery({
    queryKey: ["library", { status, listId, sort }],
    queryFn: () => api.library({ status: status || undefined, list_id: listId, sort }),
  });
  const entries = useMemo(() => {
    const all = lib.data?.entries ?? [];
    const needle = q.trim().toLowerCase();
    if (!needle) return all;
    return all.filter((e) =>
      [e.anime.title, e.anime.title_romaji, e.anime.title_native].some((t) => t?.toLowerCase().includes(needle)),
    );
  }, [lib.data, q]);
  const counts = lib.data?.counts ?? {};
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const listMap = new Map(lists.data?.map((l) => [l.id, l]));
  const activeList = listId ? listMap.get(listId) : undefined;
  // keep the modal in sync with fresh data after edits
  const editingFresh = editing ? entries.find((e) => e.id === editing.id) ?? editing : null;

  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(sp);
    if (v) next.set(k, v);
    else next.delete(k);
    setSp(next, { replace: true });
  };

  return (
    <div>
      <header className="mb-5 flex flex-wrap items-center gap-3">
        <h1 className="mr-auto flex items-center gap-2 text-2xl font-semibold">
          Library
          {activeList && (
            <span className="chip chip-on ml-1 text-sm" style={{ borderColor: activeList.color }}>
              <span className="h-2 w-2 rounded-full" style={{ background: activeList.color }} />
              {activeList.name}
              <button onClick={() => setParam("list", "")} className="ml-1 text-ink-300 hover:text-white">×</button>
            </span>
          )}
        </h1>
        <Link to="/explore" className="btn-primary"><Plus size={15} /> Add anime</Link>
      </header>

      <div className="mb-4 flex flex-wrap gap-1.5 border-b border-ink-800 pb-3">
        <button className={clsx("chip", !status && "chip-on")} onClick={() => setParam("status", "")}>All <span className="text-ink-400">{total}</span></button>
        {STATUSES.map((s) => (
          <button key={s.value} className={clsx("chip", status === s.value && "chip-on")} onClick={() => setParam("status", s.value)}>
            <span className={clsx("h-2 w-2 rounded-full", s.color)} /> {s.label} <span className="text-ink-400">{counts[s.value] ?? 0}</span>
          </button>
        ))}
      </div>

      <div className="mb-5 flex flex-wrap items-center gap-2">
        <div className="relative min-w-52 flex-1">
          <Search size={15} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-400" />
          <input className="input pl-9" placeholder="Filter your library…" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <select className="input w-auto" value={listId ?? ""} onChange={(e) => setParam("list", e.target.value)}>
          <option value="">All lists</option>
          {lists.data?.map((l) => <option key={l.id} value={l.id}>{l.name}</option>)}
        </select>
        <select className="input w-auto" value={sort} onChange={(e) => setParam("sort", e.target.value)}>
          {SORTS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <div className="flex rounded-lg border border-ink-600">
          {(["list", "grid"] as const).map((v) => (
            <button key={v} className={clsx("px-2.5 py-2", view === v ? "bg-ink-700 text-white" : "text-ink-400")}
              onClick={() => { setView(v); localStorage.setItem("libraryView", v); }} title={`${v} view`}>
              {v === "list" ? <ListIcon size={16} /> : <LayoutGrid size={16} />}
            </button>
          ))}
        </div>
      </div>

      {lib.isLoading ? (
        <div className="text-ink-400">Loading…</div>
      ) : entries.length === 0 ? (
        <Empty>
          {total === 0 ? <>Your library is empty. <Link to="/explore" className="text-violet-300">Explore anime</Link> to add some.</> : "Nothing here."}
        </Empty>
      ) : view === "grid" ? (
        <CardGrid>
          {entries.map((e) => (
            <AnimeCard
              key={e.id}
              anime={{ ...e.anime, entry: { id: e.id, status: e.status, progress: e.progress, score: e.score, list_ids: e.list_ids } }}
              footer={
                <div className="mt-2 flex items-center gap-1.5">
                  <button className="btn-outline flex-1 px-2 py-1 text-xs" onClick={(ev) => { ev.preventDefault(); setEditing(e); }}>Edit</button>
                  {e.status !== "completed" && (
                    <button className="btn-outline px-2 py-1 text-xs" onClick={(ev) => { ev.preventDefault(); inc.mutate(e.id); }}>+1</button>
                  )}
                </div>
              }
            />
          ))}
        </CardGrid>
      ) : (
        <div className="card divide-y divide-ink-800">
          {entries.map((e) => {
            const a = e.anime;
            return (
              <div key={e.id} className="flex items-center gap-3 px-3 py-2.5 hover:bg-ink-850">
                <Link to={`/anime/${a.id}`} className="h-16 w-11 shrink-0 overflow-hidden rounded-md">
                  <Poster anime={a} className="h-full w-full" />
                </Link>
                <div className="min-w-0 flex-1">
                  <Link to={`/anime/${a.id}`} className="line-clamp-2 text-sm font-medium hover:text-violet-200 sm:line-clamp-1">{a.title}</Link>
                  <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink-400">
                    <span>{statusLabel(e.status)}</span>
                    <span>· {formatLabel(a.format)}</span>
                    {e.last_watched_at && <span>· watched {timeAgo(e.last_watched_at)}</span>}
                    {e.list_ids.map((id) => {
                      const l = listMap.get(id);
                      return l ? (
                        <span key={id} className="inline-flex items-center gap-1 rounded-full px-1.5 py-0.5 text-[10px]" style={{ background: `${l.color}22`, color: l.color }}>
                          {l.name}
                        </span>
                      ) : null;
                    })}
                  </div>
                </div>
                <div className="hidden w-36 sm:block">
                  <div className="mb-1 text-right text-xs tabular-nums text-ink-300">{e.progress}/{a.episodes ?? "?"}</div>
                  <div className="h-1.5 overflow-hidden rounded-full bg-ink-700">
                    <div className="h-full bg-accent" style={{ width: `${a.episodes ? Math.min(100, (e.progress / a.episodes) * 100) : 0}%` }} />
                  </div>
                </div>
                <div className="hidden w-12 items-center justify-end gap-1 text-sm text-amber-300 md:flex">
                  {e.score ? <><Star size={13} fill="currentColor" />{e.score}</> : <span className="text-ink-600">–</span>}
                </div>
                {e.status !== "completed" && (!a.episodes || e.progress < a.episodes) ? (
                  <button className="btn-outline px-2 py-1 text-xs" onClick={() => inc.mutate(e.id)} disabled={inc.isPending}>+1</button>
                ) : <span className="w-[42px]" />}
                <button className="btn-ghost px-2 py-1 text-xs" onClick={() => setEditing(e)}>Edit</button>
              </div>
            );
          })}
        </div>
      )}

      {editingFresh && (
        <Modal title={editingFresh.anime.title} onClose={() => setEditing(null)}>
          <EntryEditor entry={editingFresh} onDeleted={() => setEditing(null)} />
        </Modal>
      )}
    </div>
  );
}
