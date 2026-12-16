import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Flame, Plus, RefreshCw, Sparkles } from "lucide-react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Entry } from "../api/types";
import AnimeCard, { Empty, Poster, Row } from "../components/AnimeCard";
import NowWatching from "../components/NowWatching";
import { useIncrement } from "../hooks/queries";
import { timeAgo, untilAiring } from "../lib/format";

function ContinueCard({ entry }: { entry: Entry }) {
  const inc = useIncrement();
  const a = entry.anime;
  const pct = a.episodes ? (entry.progress / a.episodes) * 100 : 0;
  return (
    <div className="card flex w-80 shrink-0 gap-3 overflow-hidden p-0">
      <Link to={`/anime/${a.id}`} className="w-20 shrink-0">
        <Poster anime={a} className="h-full w-full" />
      </Link>
      <div className="flex min-w-0 flex-1 flex-col py-3 pr-3">
        <Link to={`/anime/${a.id}`} className="line-clamp-2 text-sm font-medium hover:text-violet-200">{a.title}</Link>
        <div className="mt-1 text-xs text-ink-400">
          Episode {entry.progress}{a.episodes ? ` of ${a.episodes}` : ""} · {timeAgo(entry.last_watched_at ?? entry.updated_at)}
        </div>
        <div className="mt-auto flex items-center gap-2 pt-2">
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-ink-700">
            <div className="h-full bg-accent" style={{ width: `${pct}%` }} />
          </div>
          <button className="btn-outline px-2 py-1 text-xs" onClick={() => inc.mutate(entry.id)} disabled={inc.isPending}>
            <Plus size={13} /> Ep
          </button>
        </div>
      </div>
    </div>
  );
}

function Tile({ label, value, sub }: { label: string; value: string | number; sub?: string }) {
  return (
    <div className="card px-4 py-3">
      <div className="text-xs text-ink-400">{label}</div>
      <div className="mt-0.5 text-2xl font-semibold tabular-nums">{value}</div>
      {sub && <div className="text-[11px] text-ink-400">{sub}</div>}
    </div>
  );
}

export default function HomePage() {
  const qc = useQueryClient();
  const home = useQuery({
    queryKey: ["home"],
    queryFn: api.home,
    // While recommendations are being rebuilt in the background, check back periodically.
    refetchInterval: (q) => (q.state.data?.recs_stale ? 20_000 : false),
  });
  const dismiss = useMutation({
    mutationFn: api.dismissRec,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["home"] }),
  });
  const refresh = useMutation({
    mutationFn: api.refreshRecommendations,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["home"] }),
  });

  if (home.isLoading) return <div className="text-ink-400">Loading your home…</div>;
  if (home.error) return <Empty>Couldn't load home: {(home.error as Error).message}</Empty>;
  const d = home.data!;
  const m = d.stats.this_month;

  return (
    <div>
      <header className="mb-6 flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Welcome back</h1>
          <p className="text-sm text-ink-400">
            {d.stremio.connected
              ? `Stremio synced ${timeAgo(d.stremio.last_sync_at)}`
              : "Connect Stremio to track what you watch automatically."}
          </p>
        </div>
        {!d.stremio.connected && <Link to="/integrations" className="btn-primary">Connect Stremio</Link>}
      </header>

      <NowWatching />

      {(d.stremio.last_error || d.stremio.unmatched > 0) && (
        <Link
          to="/integrations#matching"
          className="mb-6 flex items-center gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-200"
        >
          <AlertTriangle size={17} />
          {d.stremio.last_error ?? `${d.stremio.unmatched} Stremio item(s) need matching to an anime.`}
        </Link>
      )}

      <div className="mb-9 grid grid-cols-2 gap-3 md:grid-cols-5">
        <Tile label="Episodes this month" value={m.episodes} />
        <Tile label="Hours this month" value={m.hours} />
        <Tile label="Completed this month" value={m.completed} />
        <Tile label="Watch streak" value={`${d.stats.streak}d`} sub={d.stats.streak ? "keep it going" : undefined} />
        <Tile label="All-time hours" value={d.stats.all_time.hours} sub={`${d.stats.all_time.episodes} episodes`} />
      </div>

      <Row title="Continue watching" action={<Link className="text-sm text-violet-300" to="/library?status=watching">See all</Link>}>
        {d.continue_watching.length ? (
          d.continue_watching.map((e) => <ContinueCard key={e.id} entry={e} />)
        ) : (
          <Empty>Nothing in progress. Find something in <Link className="text-violet-300" to="/explore">Explore</Link>.</Empty>
        )}
      </Row>

      <Row
        title={
          <span className="flex items-center gap-2">
            <Sparkles size={18} className="text-violet-300" /> Recommended for you
          </span>
        }
        action={
          <button className="btn-ghost text-xs" onClick={() => refresh.mutate()} disabled={refresh.isPending}>
            <RefreshCw size={13} className={refresh.isPending ? "animate-spin" : ""} />
            {refresh.isPending ? "Thinking…" : "Refresh"}
          </button>
        }
      >
        {d.recommendations.length ? (
          d.recommendations.map((r) => (
            <AnimeCard
              key={r.anime_id}
              anime={r.anime}
              reason={r.reason}
              width="w-40"
              onDismiss={() => dismiss.mutate(r.anime_id)}
            />
          ))
        ) : (
          <Empty>Add and rate a few anime and recommendations will appear here.</Empty>
        )}
      </Row>
      {d.top_genres.length > 0 && (
        <p className="-mt-6 mb-9 text-xs text-ink-400">
          Based on your taste for {d.top_genres.slice(0, 4).map(([g]) => g).join(", ")}.
        </p>
      )}

      {d.continue_story.length > 0 && (
        <Row title="Continue the story">
          {d.continue_story.map((r) => (
            <AnimeCard key={r.anime_id} anime={r.anime} reason={r.reason} width="w-40" onDismiss={() => dismiss.mutate(r.anime_id)} />
          ))}
        </Row>
      )}

      {d.airing.length > 0 && (
        <Row title={<span className="flex items-center gap-2"><Flame size={18} className="text-orange-400" /> Airing from your lists</span>}>
          {d.airing.map((e) => (
            <AnimeCard
              key={e.id}
              anime={{ ...e.anime, entry: { id: e.id, status: e.status, progress: e.progress, score: e.score, list_ids: e.list_ids } }}
              width="w-40"
              footer={
                e.anime.next_airing ? (
                  <div className="mt-1 text-[11px] text-orange-300">
                    Ep {e.anime.next_airing.episode} {untilAiring(e.anime.next_airing.airingAt)}
                  </div>
                ) : null
              }
            />
          ))}
        </Row>
      )}
    </div>
  );
}
