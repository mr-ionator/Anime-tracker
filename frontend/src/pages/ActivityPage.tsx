import { useInfiniteQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { Empty } from "../components/AnimeCard";
import { timeAgo } from "../lib/format";

const SOURCE_STYLE: Record<string, string> = {
  stremio: "bg-[#8a5aab]/20 text-[#c9a6e6]",
  anilist: "bg-sky-500/15 text-sky-300",
  mal: "bg-blue-500/15 text-blue-300",
  manual: "bg-ink-700 text-ink-300",
  import: "bg-emerald-500/15 text-emerald-300",
};

export default function ActivityPage() {
  const q = useInfiniteQuery({
    queryKey: ["activity"],
    queryFn: ({ pageParam }) => api.activity(pageParam),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) => (last.length === 50 ? last[last.length - 1].id : undefined),
  });
  const events = q.data?.pages.flat() ?? [];

  return (
    <div className="max-w-3xl">
      <h1 className="mb-1 text-2xl font-semibold">Activity</h1>
      <p className="mb-6 text-sm text-ink-400">Everything that changed in your tracker — from Stremio syncs, imports and your own edits.</p>
      {q.isLoading ? (
        <p className="text-ink-400">Loading…</p>
      ) : events.length === 0 ? (
        <Empty>No activity yet.</Empty>
      ) : (
        <div className="card divide-y divide-ink-800">
          {events.map((e) => (
            <div key={e.id} className="flex items-center gap-3 px-4 py-3">
              {e.anime?.poster ? (
                <Link to={`/anime/${e.anime.id}`}><img src={e.anime.poster} alt="" className="h-12 w-9 rounded object-cover" /></Link>
              ) : (
                <div className="h-12 w-9 rounded bg-ink-800" />
              )}
              <div className="min-w-0 flex-1">
                <div className={clsx("text-sm", e.kind === "error" && "text-rose-300", e.kind === "match_needed" && "text-amber-200")}>{e.message}
                  {e.url && <> · <a className="text-violet-300 hover:underline" href={e.url} target="_blank" rel="noreferrer">View on Simkl</a></>}
                </div>
                <div className="mt-0.5 text-xs text-ink-400">{timeAgo(e.created_at)}</div>
              </div>
              <span className={clsx("rounded-md px-2 py-0.5 text-[11px] capitalize", SOURCE_STYLE[e.source] ?? SOURCE_STYLE.manual)}>{e.source}</span>
            </div>
          ))}
        </div>
      )}
      {q.hasNextPage && (
        <div className="mt-4 text-center">
          <button className="btn-outline" onClick={() => q.fetchNextPage()} disabled={q.isFetchingNextPage}>Load older</button>
        </div>
      )}
    </div>
  );
}
