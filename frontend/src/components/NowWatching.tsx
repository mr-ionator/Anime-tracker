import { useQuery } from "@tanstack/react-query";
import { Pause, Play } from "lucide-react";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import { Poster } from "./AnimeCard";

const clock = (s: number) => {
  s = Math.max(0, Math.floor(s));
  const h = Math.floor(s / 3600);
  const mm = String(Math.floor((s % 3600) / 60)).padStart(h ? 2 : 1, "0");
  return `${h ? `${h}:` : ""}${mm}:${String(s % 60).padStart(2, "0")}`;
};

/** "9:42 PM", or "Sat 1:15 AM" when it's not today. */
function at(ms: number) {
  const d = new Date(ms);
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return d.toDateString() === new Date().toDateString() ? time : `${d.toLocaleDateString([], { weekday: "short" })} ${time}`;
}

function useNow(ms: number) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

/** What's playing in Stremio right now, with an estimated seek bar and finish times. */
export default function NowWatching() {
  const q = useQuery({ queryKey: ["now-playing"], queryFn: api.nowPlaying, refetchInterval: 20_000 });
  const now = useNow(1000);
  const np = q.data;
  if (!np) return null;

  // Server and phone clocks can differ; measure everything on the server's clock.
  const skew = Date.parse(np.server_time) - (q.dataUpdatedAt || Date.now());
  const serverNow = now + skew;
  const elapsed = np.paused ? 0 : (serverNow - Date.parse(np.position_at)) / 1000;
  const position = Math.min(np.duration_s, np.position_s + Math.max(0, elapsed));
  const pct = (position / np.duration_s) * 100;
  const episodeEnds = now + (np.duration_s - position) * 1000;
  const rest = np.remaining_episodes;
  const seasonEnds = rest ? episodeEnds + rest * np.episode_duration_s * 1000 : null;
  const a = np.anime;

  return (
    <section className="card mb-6 flex gap-4 overflow-hidden p-0">
      <Link to={`/anime/${a.id}`} className="w-24 shrink-0 sm:w-28">
        <Poster anime={a} className="h-full w-full" />
      </Link>
      <div className="min-w-0 flex-1 py-3 pr-4">
        <div className="flex items-center gap-2 text-xs font-medium uppercase tracking-wide text-violet-300">
          {np.paused ? (
            <><Pause size={12} /> Paused</>
          ) : (
            <><span className="h-2 w-2 animate-pulse rounded-full bg-emerald-400" /> Now watching</>
          )}
        </div>
        <Link to={`/anime/${a.id}`} className="mt-1 line-clamp-1 font-semibold hover:text-violet-200">{a.title}</Link>
        <div className="text-sm text-ink-300">
          Episode {np.episode}{a.episodes ? ` of ${a.episodes}` : ""}
        </div>
        <div className="mt-3 h-1.5 overflow-hidden rounded-full bg-ink-700" role="progressbar" aria-valuenow={Math.round(pct)}>
          <div className="h-full bg-accent transition-[width] duration-1000 ease-linear" style={{ width: `${pct}%` }} />
        </div>
        <div className="mt-1 flex justify-between text-xs tabular-nums text-ink-400">
          <span>{clock(position)}</span>
          <span>{clock(np.duration_s)}</span>
        </div>
        <div className="mt-2 space-y-0.5 text-sm">
          <p className="flex items-center gap-1.5">
            <Play size={13} className="text-ink-400" />
            {np.paused ? "Ends " : "Episode ends at "}
            <b>{np.paused ? `${clock(np.duration_s - position)} after you resume` : at(episodeEnds)}</b>
          </p>
          {seasonEnds && !np.paused && (
            <p className="text-ink-300">
              Binge the {rest === 1 ? "last episode" : `${rest} episodes`} {np.remaining_kind === "aired" ? "out so far" : "left"} and
              you’ll finish at <b className="text-zinc-100">{at(seasonEnds)}</b>
            </p>
          )}
          {rest === 0 && <p className="text-ink-300">{np.remaining_kind === "aired" ? "Latest aired episode" : "Final episode"}</p>}
        </div>
      </div>
    </section>
  );
}
