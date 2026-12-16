import { useInfiniteQuery, useMutation, useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { CheckSquare, Filter, Search, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import { STATUSES, type CatalogSource, type Status } from "../api/types";
import AnimeCard, { CardGrid, Empty, Row } from "../components/AnimeCard";
import { useInvalidateLibrary, useLists } from "../hooks/queries";
import { formatLabel, titleCase } from "../lib/format";

const MULTI = ["genres", "tags", "formats"] as const;
const SINGLE = ["q", "season", "year", "status", "min_score", "max_score", "min_episodes", "max_episodes", "studio", "sort", "hide_library"] as const;
const SORT_LABELS: Record<string, string> = {
  relevance: "Best match",
  popularity: "Most popular",
  score: "Highest rated",
  trending: "Trending",
  newest: "Newest",
  title: "Title A–Z",
};

function useFilterState() {
  const [sp, setSp] = useSearchParams();
  const filters = useMemo(() => {
    const f: Record<string, string | string[]> = {};
    for (const k of MULTI) f[k] = sp.getAll(k);
    for (const k of SINGLE) f[k] = sp.get(k) ?? "";
    return f as Record<(typeof MULTI)[number], string[]> & Record<(typeof SINGLE)[number], string>;
  }, [sp]);
  const set = (k: string, v: string | string[]) => {
    const next = new URLSearchParams(sp);
    next.delete(k);
    if (Array.isArray(v)) v.forEach((x) => next.append(k, x));
    else if (v) next.set(k, v);
    setSp(next, { replace: true });
  };
  const toggle = (k: (typeof MULTI)[number], v: string) =>
    set(k, filters[k].includes(v) ? filters[k].filter((x) => x !== v) : [...filters[k], v]);
  const clear = () => setSp(new URLSearchParams(), { replace: true });
  const active = MULTI.some((k) => filters[k].length) || SINGLE.some((k) => filters[k]);
  return { filters, set, toggle, clear, active, applySection: (p: Record<string, string | number>) => {
    const next = new URLSearchParams();
    Object.entries(p).forEach(([k, v]) => next.set(k, String(v)));
    setSp(next);
  } };
}

const SOURCES: { id: CatalogSource; name: string }[] = [
  { id: "anilist", name: "AniList" },
  { id: "mal", name: "MyAnimeList" },
];
const MAL_SORTS = ["score", "popularity"];

/** Whose rankings and scores Explore shows; remembered on this device. */
function useSource() {
  const [source, setSource] = useState<CatalogSource>(() =>
    localStorage.getItem("explore-source") === "mal" ? "mal" : "anilist",
  );
  const authOptions = useQuery({ queryKey: ["auth-options"], queryFn: api.authOptions, staleTime: Infinity });
  // In development the choice shows even without a MAL key, so missing setup is visible.
  const offered = !!authOptions.data && (authOptions.data.mal || authOptions.data.development);
  const choose = (s: CatalogSource) => {
    localStorage.setItem("explore-source", s);
    setSource(s);
  };
  return { source: offered ? source : ("anilist" as const), offered, choose };
}

export default function ExplorePage() {
  const { filters, set, toggle, clear, active, applySection } = useFilterState();
  const { source, offered, choose } = useSource();
  const options = useQuery({ queryKey: ["explore-filters"], queryFn: api.exploreFilters, staleTime: Infinity });
  // Open by default on wide screens; on phones they would push the results off screen.
  const [showFilters, setShowFilters] = useState(() => window.matchMedia("(min-width: 768px)").matches);
  const [search, setSearch] = useState(filters.q);
  const [tagQuery, setTagQuery] = useState("");
  const [selectMode, setSelectMode] = useState(false);
  const [selected, setSelected] = useState<number[]>([]);

  useEffect(() => setSearch(filters.q), [filters.q]);
  useEffect(() => {
    const t = setTimeout(() => search !== filters.q && set("q", search), 400);
    return () => clearTimeout(t);
  }, [search]);

  const sections = useQuery({
    queryKey: ["explore-sections", source],
    queryFn: () => api.exploreSections(source),
    enabled: !active,
    staleTime: 5 * 60_000,
  });
  const results = useInfiniteQuery({
    queryKey: ["explore-search", filters, source],
    queryFn: ({ pageParam }) => api.exploreSearch({ ...filters, source, page: pageParam, per_page: 30 }),
    initialPageParam: 1,
    getNextPageParam: (last) => (last.has_next ? last.page + 1 : undefined),
    enabled: active,
  });
  const items = results.data?.pages.flatMap((p) => p.items) ?? [];
  const years = useMemo(() => {
    const now = new Date().getFullYear() + 1;
    return Array.from({ length: now - 1960 + 1 }, (_, i) => now - i);
  }, []);
  const tagMatches = useMemo(() => {
    const q = tagQuery.trim().toLowerCase();
    if (!q) return [];
    return (options.data?.tags ?? []).filter((t) => t.name.toLowerCase().includes(q) && !filters.tags.includes(t.name)).slice(0, 8);
  }, [tagQuery, options.data, filters.tags]);

  return (
    <div>
      <header className="mb-5 flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-2xl font-semibold">Explore</h1>
        <button className={clsx("btn-outline", selectMode && "border-accent text-violet-200")} onClick={() => { setSelectMode((s) => !s); setSelected([]); }}>
          <CheckSquare size={15} /> {selectMode ? "Cancel selection" : "Select multiple"}
        </button>
        <button className="btn-outline md:hidden" onClick={() => setShowFilters((s) => !s)}>
          <Filter size={15} /> Filters
        </button>
      </header>

      {offered && (
        <div className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <span className="text-sm text-ink-400">Rankings and scores from</span>
          <div className="flex rounded-lg border border-ink-700 p-0.5" role="radiogroup" aria-label="Rankings source">
            {SOURCES.map((s) => (
              <button key={s.id} role="radio" aria-checked={source === s.id}
                className={clsx("rounded-md px-3 py-1 text-sm", source === s.id ? "bg-accent text-white" : "text-ink-300 hover:text-white")}
                onClick={() => choose(s.id)}>
                {s.name}
              </button>
            ))}
          </div>
          {source === "mal" && (
            <p className="w-full text-xs text-ink-400">
              MyAnimeList can search, and filter by season, format and airing status. Genre, tag, score, episode and
              studio filters show AniList results.
            </p>
          )}
        </div>
      )}

      <div className="relative mb-4">
        <Search size={17} className="absolute left-3 top-1/2 -translate-y-1/2 text-ink-400" />
        <input className="input py-2.5 pl-10 text-base" placeholder="Search anime by title…" value={search} onChange={(e) => setSearch(e.target.value)} />
      </div>

      {showFilters && (
        <div className="card mb-6 space-y-4 p-4">
          <div>
            <div className="label">Genres</div>
            <div className="flex flex-wrap gap-1.5">
              {options.data?.genres.map((g) => (
                <button key={g} className={clsx("chip", filters.genres.includes(g) && "chip-on")} onClick={() => toggle("genres", g)}>{g}</button>
              ))}
            </div>
          </div>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            <div className="relative">
              <div className="label">Tags</div>
              <input className="input" placeholder="e.g. Isekai, Time Travel" value={tagQuery} onChange={(e) => setTagQuery(e.target.value)} />
              {tagMatches.length > 0 && (
                <div className="absolute z-20 mt-1 w-full rounded-lg border border-ink-600 bg-ink-850 py-1 shadow-xl">
                  {tagMatches.map((t) => (
                    <button key={t.name} className="block w-full px-3 py-1.5 text-left text-sm hover:bg-ink-800" onClick={() => { toggle("tags", t.name); setTagQuery(""); }}>
                      {t.name} <span className="text-xs text-ink-400">· {t.category}</span>
                    </button>
                  ))}
                </div>
              )}
              {filters.tags.length > 0 && (
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {filters.tags.map((t) => (
                    <button key={t} className="chip chip-on" onClick={() => toggle("tags", t)}>{t} <X size={11} /></button>
                  ))}
                </div>
              )}
            </div>
            <div>
              <div className="label">Season</div>
              <div className="flex gap-2">
                <select className="input" value={filters.season} onChange={(e) => set("season", e.target.value)}>
                  <option value="">Any season</option>
                  {options.data?.seasons.map((s) => <option key={s} value={s}>{titleCase(s)}</option>)}
                </select>
                <select className="input" value={filters.year} onChange={(e) => set("year", e.target.value)}>
                  <option value="">Any year</option>
                  {years.map((y) => <option key={y} value={y}>{y}</option>)}
                </select>
              </div>
            </div>
            <div>
              <div className="label">Airing status</div>
              <select className="input" value={filters.status} onChange={(e) => set("status", e.target.value)}>
                <option value="">Any</option>
                <option value="RELEASING">Airing now</option>
                <option value="FINISHED">Finished</option>
                <option value="NOT_YET_RELEASED">Upcoming</option>
                <option value="HIATUS">On hiatus</option>
              </select>
            </div>
            <div>
              <div className="label">Studio</div>
              <input className="input" placeholder="e.g. MAPPA, Kyoto Animation" defaultValue={filters.studio}
                onBlur={(e) => set("studio", e.target.value.trim())}
                onKeyDown={(e) => e.key === "Enter" && set("studio", (e.target as HTMLInputElement).value.trim())} />
            </div>
          </div>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-4">
            <div>
              <div className="label">Format</div>
              <div className="flex flex-wrap gap-1.5">
                {options.data?.formats.filter((f) => f !== "MUSIC").map((f) => (
                  <button key={f} className={clsx("chip", filters.formats.includes(f) && "chip-on")} onClick={() => toggle("formats", f)}>{formatLabel(f)}</button>
                ))}
              </div>
            </div>
            <div>
              <div className="label">Score (%)</div>
              <div className="flex items-center gap-2">
                <input className="input" type="number" min={0} max={100} placeholder="Min" value={filters.min_score} onChange={(e) => set("min_score", e.target.value)} />
                <span className="text-ink-400">–</span>
                <input className="input" type="number" min={0} max={100} placeholder="Max" value={filters.max_score} onChange={(e) => set("max_score", e.target.value)} />
              </div>
            </div>
            <div>
              <div className="label">Episodes</div>
              <div className="flex items-center gap-2">
                <input className="input" type="number" min={0} placeholder="Min" value={filters.min_episodes} onChange={(e) => set("min_episodes", e.target.value)} />
                <span className="text-ink-400">–</span>
                <input className="input" type="number" min={0} placeholder="Max" value={filters.max_episodes} onChange={(e) => set("max_episodes", e.target.value)} />
              </div>
            </div>
            <div>
              <div className="label">Sort by</div>
              <select className="input" value={filters.sort} onChange={(e) => set("sort", e.target.value)}>
                <option value="">{filters.q ? "Best match" : "Most popular"}</option>
                {Object.entries(SORT_LABELS)
                  .filter(([k]) => source === "anilist" || MAL_SORTS.includes(k))
                  .map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </div>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-sm text-ink-300">
              <input type="checkbox" className="accent-violet-500" checked={filters.hide_library === "true"} onChange={(e) => set("hide_library", e.target.checked ? "true" : "")} />
              Hide anime already in my library
            </label>
            {active && <button className="btn-ghost text-xs" onClick={clear}><X size={13} /> Clear all filters</button>}
          </div>
        </div>
      )}

      {!active ? (
        sections.isLoading ? (
          <div className="text-ink-400">Loading…</div>
        ) : sections.error ? (
          <Empty>{(sections.error as Error).message}</Empty>
        ) : (
          sections.data?.filter((s) => s.items.length > 0).map((s) => (
            <Row key={s.key} title={s.title} action={<button className="text-sm text-violet-300" onClick={() => applySection(s.filters)}>See all</button>}>
              {s.items.map((a) => (
                <AnimeCard key={a.id} anime={a} width="w-40" selectable={selectMode} selected={selected.includes(a.id)}
                  onSelect={() => setSelected((x) => (x.includes(a.id) ? x.filter((i) => i !== a.id) : [...x, a.id]))} />
              ))}
            </Row>
          ))
        )
      ) : results.isLoading ? (
        <div className="text-ink-400">Searching…</div>
      ) : results.error ? (
        <Empty>{(results.error as Error).message}</Empty>
      ) : items.length === 0 ? (
        <Empty>No anime match these filters.</Empty>
      ) : (
        <>
          {results.data?.pages[0].notice && <p className="mb-2 text-sm text-amber-300">{results.data.pages[0].notice}</p>}
          {results.data?.pages[0].total != null && <p className="mb-3 text-sm text-ink-400">{results.data.pages[0].total} results</p>}
          <CardGrid>
            {items.map((a) => (
              <AnimeCard key={a.id} anime={a} selectable={selectMode} selected={selected.includes(a.id)}
                onSelect={() => setSelected((x) => (x.includes(a.id) ? x.filter((i) => i !== a.id) : [...x, a.id]))} />
            ))}
          </CardGrid>
          {results.hasNextPage && (
            <div className="mt-6 text-center">
              <button className="btn-outline" onClick={() => results.fetchNextPage()} disabled={results.isFetchingNextPage}>
                {results.isFetchingNextPage ? "Loading…" : "Load more"}
              </button>
            </div>
          )}
        </>
      )}

      {selectMode && selected.length > 0 && <BulkBar ids={selected} onDone={() => { setSelected([]); setSelectMode(false); }} />}
    </div>
  );
}

function BulkBar({ ids, onDone }: { ids: number[]; onDone: () => void }) {
  const lists = useLists();
  const invalidate = useInvalidateLibrary();
  const [status, setStatus] = useState<Status>("plan_to_watch");
  const [listIds, setListIds] = useState<number[]>([]);
  const bulk = useMutation({
    mutationFn: () => api.bulkAdd({ anime_ids: ids, status, list_ids: listIds }),
    onSuccess: () => { invalidate(); onDone(); },
  });
  return (
    <div className="fixed inset-x-0 bottom-16 z-40 mx-auto flex w-[min(56rem,calc(100%-2rem))] flex-wrap items-center gap-3 rounded-xl border border-accent/50 bg-ink-850 px-4 py-3 shadow-2xl md:bottom-6">
      <span className="text-sm font-medium">{ids.length} selected</span>
      <select className="input w-auto" value={status} onChange={(e) => setStatus(e.target.value as Status)}>
        {STATUSES.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
      </select>
      <div className="flex flex-wrap gap-1">
        {lists.data?.map((l) => (
          <button key={l.id} className={clsx("chip", listIds.includes(l.id) && "chip-on")}
            onClick={() => setListIds((x) => (x.includes(l.id) ? x.filter((i) => i !== l.id) : [...x, l.id]))}>
            <span className="h-2 w-2 rounded-full" style={{ background: l.color }} /> {l.name}
          </button>
        ))}
      </div>
      <button className="btn-primary ml-auto" onClick={() => bulk.mutate()} disabled={bulk.isPending}>
        {bulk.isPending ? "Adding…" : `Add ${ids.length} to library`}
      </button>
      {bulk.error && <span className="w-full text-xs text-rose-300">{(bulk.error as Error).message}</span>}
    </div>
  );
}
