import { useQuery } from "@tanstack/react-query";
import { Star } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api } from "../api/client";
import AnimeCard, { Empty, Poster, Row } from "../components/AnimeCard";
import EntryEditor from "../components/EntryEditor";
import { QuickAddPanel } from "../components/QuickAdd";
import { formatLabel, titleCase, untilAiring } from "../lib/format";

function cleanDescription(html: string | null): string {
  if (!html) return "";
  return html.replace(/<br\s*\/?>/gi, "\n").replace(/<[^>]+>/g, "").replace(/\n{3,}/g, "\n\n").trim();
}

export default function AnimePage() {
  const id = Number(useParams().id);
  const q = useQuery({ queryKey: ["anime", id], queryFn: () => api.anime(id), enabled: Number.isFinite(id) });
  const [expanded, setExpanded] = useState(false);

  if (q.isLoading) return <div className="text-ink-400">Loading…</div>;
  if (q.error || !q.data) return <Empty>Couldn't load this anime. {(q.error as Error)?.message}</Empty>;
  const { anime: a, entry, relations, recommendations } = q.data;
  const desc = cleanDescription(a.description);

  return (
    <div>
      <div className="relative -mx-4 -mt-6 mb-6 h-56 overflow-hidden md:-mx-8 md:h-72">
        {a.banner ? (
          <img src={a.banner} alt="" className="h-full w-full object-cover opacity-60" />
        ) : (
          <div className="h-full w-full" style={{ background: `linear-gradient(135deg, ${a.color ?? "#4c1d95"}, #0b0b12)` }} />
        )}
        <div className="absolute inset-0 bg-gradient-to-t from-ink-950 via-ink-950/40 to-transparent" />
      </div>

      <div className="-mt-40 flex flex-col gap-6 md:-mt-48 md:flex-row">
        <div className="relative w-44 shrink-0 md:w-56">
          <Poster anime={a} className="aspect-[2/3] w-full rounded-xl border border-ink-700 shadow-2xl" />
        </div>
        <div className="relative min-w-0 flex-1 md:pt-24">
          <h1 className="text-2xl font-bold md:text-3xl">{a.title}</h1>
          {a.title_romaji && a.title_romaji !== a.title && <div className="text-sm text-ink-400">{a.title_romaji}</div>}
          <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink-300">
            {a.average_score != null && (
              <span className="flex items-center gap-1 text-amber-300"><Star size={14} fill="currentColor" /> {a.average_score}%</span>
            )}
            <span>{formatLabel(a.format)}</span>
            {a.episodes && <span>{a.episodes} episodes</span>}
            {a.episode_duration && <span>{a.episode_duration} min</span>}
            {a.season && a.season_year && <span>{titleCase(a.season)} {a.season_year}</span>}
            {a.airing_status && <span>{titleCase(a.airing_status)}</span>}
            {a.studios.length > 0 && <span>{a.studios.join(", ")}</span>}
          </div>
          {a.next_airing && (
            <div className="mt-2 text-sm text-orange-300">Episode {a.next_airing.episode} airs {untilAiring(a.next_airing.airingAt)}</div>
          )}
          <div className="mt-3 flex flex-wrap gap-1.5">
            {a.genres.map((g) => (
              <Link key={g} to={`/explore?genres=${encodeURIComponent(g)}`} className="chip">{g}</Link>
            ))}
          </div>
          {desc && (
            <div className="mt-4 max-w-3xl whitespace-pre-line text-sm leading-relaxed text-ink-300">
              {expanded || desc.length < 500 ? desc : `${desc.slice(0, 500)}…`}
              {desc.length >= 500 && (
                <button className="ml-2 text-violet-300" onClick={() => setExpanded((x) => !x)}>{expanded ? "Less" : "More"}</button>
              )}
            </div>
          )}
          {a.tags.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1">
              {a.tags.slice(0, 12).map((t) => (
                <Link key={t.name} to={`/explore?tags=${encodeURIComponent(t.name)}`} className="rounded-md bg-ink-800 px-2 py-0.5 text-[11px] text-ink-300 hover:bg-ink-700">
                  {t.name} <span className="text-ink-400">{t.rank}%</span>
                </Link>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="card my-8 p-5">
        <h2 className="mb-4 text-lg font-semibold">{entry ? "Your entry" : "Add to your library"}</h2>
        {entry ? (
          <EntryEditor entry={entry} />
        ) : (
          <div className="max-w-xs rounded-xl border border-ink-700 bg-ink-850">
            <QuickAddPanel anime={{ ...a, entry: null }} />
          </div>
        )}
      </div>

      {relations.length > 0 && (
        <Row title="Related">
          {relations.map((r) => (
            <AnimeCard key={`${r.kind}-${r.anime.id}`} anime={r.anime} width="w-36" reason={titleCase(r.kind)} />
          ))}
        </Row>
      )}
      {recommendations.length > 0 && (
        <Row title="Fans also liked">
          {recommendations.map((r) => <AnimeCard key={r.id} anime={r} width="w-36" />)}
        </Row>
      )}
    </div>
  );
}
