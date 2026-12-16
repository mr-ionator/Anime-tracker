import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { AlertTriangle, CheckCircle2, Download, Link2, RefreshCw, Search, Unplug } from "lucide-react";
import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { IntegrationInfo, StremioItem } from "../api/types";
import { Poster } from "../components/AnimeCard";
import Modal from "../components/Modal";
import StremioAddon from "../components/StremioAddon";
import { useInvalidateLibrary } from "../hooks/queries";
import { formatLabel, timeAgo } from "../lib/format";

const META = {
  stremio: { name: "Stremio", blurb: "Pulls your watch progress every few minutes. Episodes you finish in Stremio update your tracker automatically." },
  anilist: { name: "AniList", blurb: "Imports your existing list when you connect, then mirrors your status, progress and score to your AniList profile." },
  mal: { name: "MyAnimeList", blurb: "Imports your existing list when you connect, then mirrors your status, progress and score to MyAnimeList." },
  trakt: { name: "Trakt", blurb: "Brings in anime you watch in apps that report to Trakt (Kodi addons, Plex, Jellyfin, Infuse and more), including what's playing right now." },
  simkl: { name: "Simkl", blurb: "Brings in anime progress from apps and browser extensions that report to Simkl, including Netflix and Crunchyroll on a computer." },
} as const;

const TRACKER_STYLE = { trakt: ["bg-[#9f42c6]", "T"], simkl: ["bg-[#0b0f10] border border-ink-600", "S"] } as const;

/** Trakt / Simkl: read-only sources of watch progress. */
function TrackerCard({ info }: { info: IntegrationInfo }) {
  const qc = useQueryClient();
  const invalidate = useInvalidateLibrary();
  const provider = info.provider as "trakt" | "simkl";
  const meta = META[provider];
  const refresh = () => { qc.invalidateQueries({ queryKey: ["integrations"] }); invalidate(); };
  const connect = useMutation({ mutationFn: () => api.oauthUrl(provider), onSuccess: ({ url }) => { window.location.href = url; } });
  const sync = useMutation({ mutationFn: () => api.trackerSync(provider), onSuccess: refresh });
  const disconnect = useMutation({ mutationFn: () => api.disconnect(provider), onSuccess: refresh });
  const [style, letter] = TRACKER_STYLE[provider];
  return (
    <div className="card p-5">
      <div className="flex flex-wrap items-start gap-3">
        <div className={clsx("flex h-10 w-10 items-center justify-center rounded-lg text-lg font-bold", style)}>{letter}</div>
        <div className="min-w-0 flex-1 basis-60">
          <h2 className="font-semibold">{meta.name}</h2>
          <p className="text-sm text-ink-400">{meta.blurb}</p>
          <div className="mt-2 text-sm"><StatusLine i={info} /></div>
          {info.last_error && <p className="mt-2 flex items-center gap-1.5 text-sm text-amber-300"><AlertTriangle size={14} /> {info.last_error}</p>}
          {!info.configured && <p className="mt-2 text-xs text-ink-400">Not set up on this server yet (set {provider.toUpperCase()}_CLIENT_ID / _SECRET).</p>}
          {sync.isSuccess && <p className="mt-2 text-sm text-emerald-300">Synced: {sync.data.updated} update(s).</p>}
          {(connect.error || sync.error) && <p className="mt-2 text-sm text-rose-300">{(connect.error || sync.error)!.message}</p>}
          {provider === "simkl" && info.connected && (
            <p className="mt-2 text-xs text-ink-400">Progress data from <a className="text-violet-300 hover:underline" href="https://simkl.com" target="_blank" rel="noreferrer">Simkl</a>.</p>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {info.connected ? (
            <>
              <button className="btn-outline" onClick={() => sync.mutate()} disabled={sync.isPending}><RefreshCw size={15} className={clsx(sync.isPending && "animate-spin")} /> Sync now</button>
              <button className="btn-danger" onClick={() => confirm(`Disconnect ${meta.name}?`) && disconnect.mutate()}><Unplug size={15} /></button>
            </>
          ) : (
            <button className="btn-primary" disabled={!info.configured || connect.isPending} onClick={() => connect.mutate()}>Connect</button>
          )}
        </div>
      </div>
    </div>
  );
}

function StatusLine({ i }: { i: IntegrationInfo }) {
  if (!i.connected) return <span className="text-ink-400">Not connected</span>;
  return (
    <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span className="flex items-center gap-1 text-emerald-300"><CheckCircle2 size={14} /> Connected{i.username ? ` as ${i.username}` : ""}</span>
      <span className="text-ink-400">Last sync {timeAgo(i.last_sync_at)}</span>
      {i.pending_pushes > 0 && <span className="text-ink-400">{i.pending_pushes} update(s) queued</span>}
    </span>
  );
}

function StremioCard({ info }: { info: IntegrationInfo }) {
  const qc = useQueryClient();
  const invalidate = useInvalidateLibrary();
  const [key, setKey] = useState("");
  const [show, setShow] = useState(!info.connected);
  const refresh = () => { qc.invalidateQueries({ queryKey: ["integrations"] }); qc.invalidateQueries({ queryKey: ["stremio-items"] }); invalidate(); };
  const connect = useMutation({ mutationFn: () => api.connectStremio(key), onSuccess: () => { setKey(""); setShow(false); refresh(); } });
  const sync = useMutation({ mutationFn: api.syncStremio, onSuccess: refresh });
  const disconnect = useMutation({ mutationFn: () => api.disconnect("stremio"), onSuccess: refresh });

  // Sign in by link: the user approves on stremio.com while we keep checking.
  const link = useMutation({ mutationFn: api.stremioLink });
  const approval = useQuery({
    queryKey: ["stremio-link", link.data?.code],
    queryFn: () => api.stremioLinkCheck(link.data!.code),
    enabled: !!link.data,
    refetchInterval: (q) => (q.state.data?.connected || q.state.error ? false : 3000),
    retry: false,
    gcTime: 0,
  });
  useEffect(() => {
    if (!approval.data?.connected) return;
    link.reset();
    setShow(false);
    refresh();
  }, [approval.data]);

  return (
    <div className="card p-5">
      <div className="flex flex-wrap items-start gap-3">
        <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-[#8a5aab] text-lg font-bold">S</div>
        <div className="min-w-0 flex-1 basis-60">
          <h2 className="font-semibold">Stremio</h2>
          <p className="text-sm text-ink-400">{META.stremio.blurb}</p>
          <div className="mt-2 text-sm"><StatusLine i={info} /></div>
          {info.last_error && <p className="mt-2 flex items-center gap-1.5 text-sm text-amber-300"><AlertTriangle size={14} /> {info.last_error}</p>}
          {sync.data && (
            <p className="mt-2 text-sm text-ink-300">
              Checked {sync.data.checked} items · {sync.data.updated.length ? sync.data.updated.join(", ") : "no new progress"}
              {sync.data.unmatched > 0 && ` · ${sync.data.unmatched} need matching`}
            </p>
          )}
          {sync.error && <p className="mt-2 text-sm text-rose-300">{sync.error.message}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {info.connected && (
            <>
              <button className="btn-primary" onClick={() => sync.mutate()} disabled={sync.isPending}>
                <RefreshCw size={15} className={sync.isPending ? "animate-spin" : ""} /> Sync now
              </button>
              <button className="btn-outline" onClick={() => setShow((s) => !s)}>Reconnect</button>
              <button className="btn-danger" onClick={() => confirm("Disconnect Stremio?") && disconnect.mutate()}><Unplug size={15} /></button>
            </>
          )}
        </div>
      </div>

      {show && (
        <div className="mt-5 rounded-xl border border-ink-700 bg-ink-850 p-4">
          {link.data && !approval.error ? (
            <div className="text-sm">
              <a className="btn-primary" href={link.data.link} target="_blank" rel="noreferrer">
                <Link2 size={15} /> Open Stremio and approve
              </a>
              <p className="mt-2 flex items-center gap-2 text-ink-300">
                <RefreshCw size={14} className="animate-spin" /> Waiting for you to approve (code {link.data.code})…
              </p>
            </div>
          ) : (
            <button className="btn-primary" onClick={() => link.mutate()} disabled={link.isPending}>
              <Link2 size={15} /> {link.isPending ? "Please wait…" : "Sign in with Stremio"}
            </button>
          )}
          {(link.error || approval.error) && <p className="mt-2 text-sm text-rose-300">{(link.error || approval.error)!.message}</p>}
          <p className="mt-3 text-xs text-ink-400">
            You sign in on Stremio’s own page, so your password is never shared with us. The access it grants is
            encrypted and only used to read your library.
          </p>
          <details className="mt-3 text-xs text-ink-400">
            <summary className="cursor-pointer">Advanced: paste an auth key instead</summary>
            <p className="my-2">
              On a computer, sign in at web.stremio.com, open DevTools (F12) → Console and run{" "}
              <code className="break-all rounded bg-ink-800 px-1.5 py-0.5">JSON.parse(localStorage.getItem("profile")).auth.key</code>
            </p>
            <div className="flex gap-2">
              <input className="input font-mono" placeholder="auth key" value={key} onChange={(e) => setKey(e.target.value)} />
              <button className="btn-outline" disabled={key.trim().length < 10 || connect.isPending} onClick={() => connect.mutate()}>
                {connect.isPending ? "Checking…" : "Connect"}
              </button>
            </div>
          </details>
          {connect.error && <p className="mt-2 text-sm text-rose-300">{connect.error.message}</p>}
          {connect.isSuccess && <p className="mt-2 text-sm text-emerald-300">Connected! Your first sync is running in the background.</p>}
          <p className="mt-3 text-xs text-ink-400">
            Tip: for the most accurate matching, watch anime through the <b>Anime Kitsu</b> addon in Stremio. Shows from Cinemeta (IMDb ids) are matched automatically when possible, or appear under “Needs matching”.
          </p>
        </div>
      )}
    </div>
  );
}

function ListServiceCard({ info }: { info: IntegrationInfo }) {
  const qc = useQueryClient();
  const provider = info.provider as "anilist" | "mal";
  const meta = META[provider];
  const connect = useMutation({ mutationFn: () => api.oauthUrl(provider), onSuccess: ({ url }) => { window.location.href = url; } });
  const importer = useMutation({ mutationFn: () => api.importList(provider) });
  const disconnect = useMutation({ mutationFn: () => api.disconnect(provider), onSuccess: () => qc.invalidateQueries({ queryKey: ["integrations"] }) });

  return (
    <div className="card p-5">
      <div className="flex flex-wrap items-start gap-3">
        <div className={clsx("flex h-10 w-10 items-center justify-center rounded-lg text-sm font-bold", provider === "anilist" ? "bg-[#02a9ff]" : "bg-[#2e51a2]")}>
          {provider === "anilist" ? "AL" : "MAL"}
        </div>
        <div className="min-w-0 flex-1 basis-60">
          <h2 className="font-semibold">{meta.name}</h2>
          <p className="text-sm text-ink-400">{meta.blurb}</p>
          <div className="mt-2 text-sm"><StatusLine i={info} /></div>
          {info.last_error && <p className="mt-2 flex items-center gap-1.5 text-sm text-amber-300"><AlertTriangle size={14} /> {info.last_error}</p>}
          {!info.configured && <p className="mt-2 text-xs text-ink-400">Not configured on this server yet (set the {provider === "anilist" ? "ANILIST" : "MAL"}_CLIENT_ID / _SECRET env vars).</p>}
          {importer.isSuccess && <p className="mt-2 text-sm text-emerald-300">Import started — check Activity in a minute.</p>}
          {(connect.error || importer.error) && <p className="mt-2 text-sm text-rose-300">{(connect.error || importer.error)!.message}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          {info.connected ? (
            <>
              <button className="btn-outline" onClick={() => importer.mutate()} disabled={importer.isPending}><Download size={15} /> Import list</button>
              <button className="btn-danger" onClick={() => confirm(`Disconnect ${meta.name}?`) && disconnect.mutate()}><Unplug size={15} /></button>
            </>
          ) : (
            <button className="btn-primary" disabled={!info.configured || connect.isPending} onClick={() => connect.mutate()}>Connect</button>
          )}
        </div>
      </div>
    </div>
  );
}

function MatchModal({ item, onClose }: { item: StremioItem; onClose: () => void }) {
  const qc = useQueryClient();
  const invalidate = useInvalidateLibrary();
  const [q, setQ] = useState(item.name ?? "");
  const [term, setTerm] = useState(item.name ?? "");
  const [offset, setOffset] = useState(0);
  const results = useQuery({ queryKey: ["match-search", term], queryFn: () => api.exploreSearch({ q: term, per_page: 12 }), enabled: !!term });
  const match = useMutation({
    mutationFn: (animeId: number) => api.matchItem(item.id, animeId, offset),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["stremio-items"] }); qc.invalidateQueries({ queryKey: ["integrations"] }); invalidate(); onClose(); },
  });
  return (
    <Modal title={`Link “${item.name}”`} onClose={onClose}>
      <p className="mb-3 text-sm text-ink-400">
        Stremio id <code className="text-xs">{item.stremio_id}</code>
        {item.season != null && <> · season {item.season}</>}{item.episode != null && <> · last episode {item.episode}</>}.
        Pick the matching anime; we'll remember it for future syncs.
      </p>
      <form className="mb-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); setTerm(q); }}>
        <input className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search AniList…" />
        <button className="btn-outline"><Search size={15} /></button>
      </form>
      {item.season != null && item.season > 1 && (
        <label className="mb-3 flex items-center gap-2 text-sm text-ink-300">
          Episode offset
          <input type="number" min={0} className="input w-24" value={offset} onChange={(e) => setOffset(Number(e.target.value) || 0)} />
          <span className="text-xs text-ink-400">Use if Stremio numbers this season's episodes continuing from earlier seasons.</span>
        </label>
      )}
      <div className="max-h-[50vh] space-y-1 overflow-y-auto">
        {results.isLoading && <p className="text-sm text-ink-400">Searching…</p>}
        {results.data?.items.map((a) => (
          <button key={a.id} className="flex w-full items-center gap-3 rounded-lg p-2 text-left hover:bg-ink-800" onClick={() => match.mutate(a.id)} disabled={match.isPending}>
            <Poster anime={a} className="h-14 w-10 shrink-0 rounded" />
            <div className="min-w-0">
              <div className="truncate text-sm font-medium">{a.title}</div>
              <div className="text-xs text-ink-400">{[formatLabel(a.format), a.season_year, a.episodes && `${a.episodes} eps`].filter(Boolean).join(" · ")}</div>
            </div>
            <Link2 size={15} className="ml-auto text-ink-400" />
          </button>
        ))}
      </div>
      {match.error && <p className="mt-2 text-sm text-rose-300">{match.error.message}</p>}
    </Modal>
  );
}

function MatchingQueue() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<"unmatched" | "not_anime" | "ignored">("unmatched");
  const [matching, setMatching] = useState<StremioItem | null>(null);
  const items = useQuery({ queryKey: ["stremio-items", tab], queryFn: () => api.stremioItems(tab) });
  const ignore = useMutation({
    mutationFn: ({ id, ignored }: { id: number; ignored: boolean }) => api.ignoreItem(id, ignored),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["stremio-items"] }); qc.invalidateQueries({ queryKey: ["integrations"] }); },
  });
  return (
    <section id="matching" className="card p-5">
      <h2 className="font-semibold">Needs matching</h2>
      <p className="mb-3 text-sm text-ink-400">Stremio items we couldn't identify automatically. Link them once and future episodes sync on their own.</p>
      <div className="mb-3 flex gap-1.5">
        {([["unmatched", "Needs matching"], ["not_anime", "Not anime (ignored)"], ["ignored", "Hidden"]] as const).map(([k, v]) => (
          <button key={k} className={clsx("chip", tab === k && "chip-on")} onClick={() => setTab(k)}>{v}</button>
        ))}
      </div>
      {items.data?.length === 0 && <p className="py-4 text-sm text-ink-400">{tab === "unmatched" ? "All caught up 🎉" : "Nothing here."}</p>}
      <div className="divide-y divide-ink-800">
        {items.data?.map((it) => (
          <div key={it.id} className="flex items-center gap-3 py-2.5">
            {it.poster ? <img src={it.poster} alt="" className="h-14 w-10 shrink-0 rounded object-cover" /> : <div className="h-14 w-10 shrink-0 rounded bg-ink-800" />}
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium">{it.name}</div>
              <div className="text-xs text-ink-400">
                {it.stremio_id}{it.season != null && ` · S${it.season}`}{it.episode != null && ` E${it.episode}`} · {timeAgo(it.last_watched_at)}
              </div>
            </div>
            <button className="btn-primary px-3 py-1.5 text-xs" onClick={() => setMatching(it)}><Link2 size={13} /> Link</button>
            {tab === "unmatched" ? (
              <button className="btn-ghost px-3 py-1.5 text-xs" onClick={() => ignore.mutate({ id: it.id, ignored: true })}>Hide</button>
            ) : tab === "ignored" ? (
              <button className="btn-ghost px-3 py-1.5 text-xs" onClick={() => ignore.mutate({ id: it.id, ignored: false })}>Unhide</button>
            ) : null}
          </div>
        ))}
      </div>
      {matching && <MatchModal item={matching} onClose={() => setMatching(null)} />}
    </section>
  );
}

export default function IntegrationsPage() {
  const [sp] = useSearchParams();
  const q = useQuery({ queryKey: ["integrations"], queryFn: api.integrations, refetchInterval: 30_000 });
  const byProvider = Object.fromEntries((q.data ?? []).map((i) => [i.provider, i]));
  const connected = sp.get("connected");
  const error = sp.get("error");
  useEffect(() => {
    if (window.location.hash === "#matching") document.getElementById("matching")?.scrollIntoView();
  }, [q.data]);

  return (
    <div className="max-w-4xl space-y-5">
      <div>
        <h1 className="text-2xl font-semibold">Integrations</h1>
        <p className="text-sm text-ink-400">Connect Stremio to track automatically, and mirror your list to AniList and MyAnimeList.</p>
      </div>
      {sp.get("welcome") && (
        <div className="rounded-xl border border-violet-500/30 bg-violet-500/10 px-4 py-3 text-sm text-violet-100">
          Welcome! Start by connecting Stremio below, or import your existing AniList / MAL list.
        </div>
      )}
      {connected && <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">{META[connected as keyof typeof META]?.name ?? connected} connected. Bringing in your progress now; check Activity in a minute.</div>}
      {error && <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-4 py-3 text-sm text-rose-200">Couldn't connect {sp.get("provider")}: {error}</div>}
      {q.isLoading && <p className="text-ink-400">Loading…</p>}
      {byProvider.stremio && <StremioCard info={byProvider.stremio} />}
      <StremioAddon />
      {byProvider.stremio?.connected && <MatchingQueue />}
      {byProvider.anilist && <ListServiceCard info={byProvider.anilist} />}
      {byProvider.mal && <ListServiceCard info={byProvider.mal} />}
      <h2 className="pt-3 text-lg font-semibold">More ways to track</h2>
      <p className="-mt-3 text-sm text-ink-400">If you watch outside Stremio, connect the service your player already reports to.</p>
      {byProvider.trakt && <TrackerCard info={byProvider.trakt} />}
      {byProvider.simkl && <TrackerCard info={byProvider.simkl} />}
    </div>
  );
}
