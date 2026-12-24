import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Download, ExternalLink } from "lucide-react";
import { useState } from "react";
import { api } from "../api/client";
import { useMe } from "../hooks/queries";
import { timeAgo } from "../lib/format";

/** Install the personal Anime Tracker addon in Stremio. */
export default function StremioAddon() {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["stremio-addon"], queryFn: api.addonStatus });
  const set = (d: unknown) => qc.setQueryData(["stremio-addon"], d);
  const create = useMutation({ mutationFn: (renew: boolean) => api.addonCreate(renew), onSuccess: set });
  const [copied, setCopied] = useState(false);
  const me = useMe();
  const pages = me.data?.settings.stremio_pages ?? "stremio";
  const savePages = useMutation({
    mutationFn: (v: "stremio" | "kitsu") => api.updateMe({ settings: { ...me.data!.settings, stremio_pages: v } }),
    onSuccess: (u) => qc.setQueryData(["me"], u),
  });
  const d = status.data;
  const links = d?.installed ? d : null;

  return (
    <div className="card p-5">
      <div className="flex items-start gap-3">
        <img src="/icon-256.png" alt="" className="h-10 w-10 rounded-lg" />
        <div className="min-w-0 flex-1">
          <h2 className="font-semibold">Anime Tracker addon for Stremio</h2>
          <ul className="mt-1 list-disc space-y-0.5 pl-4 text-sm text-ink-300">
            <li>Your Watching, Plan to Watch, On Hold, Completed and Dropped lists appear on Stremio’s home screen. Tap one to play it.</li>
            <li>The moment an episode starts, it shows here as <b>Now watching</b>, with when the episode and the rest of the season will end. That includes episodes you start from Stremio’s own Discover or search.</li>
          </ul>
          {links?.last_used_at && <p className="mt-2 text-xs text-emerald-300">Stremio last used it {timeAgo(links.last_used_at)}</p>}
        </div>
      </div>
      <div className="mt-4 flex flex-wrap gap-2">
        {links ? (
          <>
            <a className="btn-primary" href={links.install_url}><Download size={15} /> Install in Stremio</a>
            <a className="btn-outline" href={links.web_install_url} target="_blank" rel="noreferrer"><ExternalLink size={15} /> Stremio Web</a>
            <button className="btn-outline" onClick={() => {
              navigator.clipboard?.writeText(links.manifest_url).then(() => setCopied(true));
            }}>
              <Copy size={15} /> {copied ? "Copied" : "Copy link"}
            </button>
          </>
        ) : (
          <button className="btn-primary" disabled={create.isPending || status.isLoading} onClick={() => create.mutate(false)}>
            <Download size={15} /> Get the addon
          </button>
        )}
      </div>
      {create.error && <p className="mt-2 text-sm text-rose-300">{create.error.message}</p>}
      {links && me.data && (
        <fieldset className="mt-4 text-sm">
          <legend className="mb-1 font-medium">When you tap a card in Stremio, open</legend>
          <label className="flex items-start gap-2 py-1">
            <input type="radio" name="stremio-pages" className="mt-1 accent-violet-500" checked={pages === "stremio"}
              disabled={savePages.isPending} onChange={() => savePages.mutate("stremio")} />
            <span>Stremio’s own page <span className="text-ink-400">(recommended: works with every stream addon and with Stremio’s Continue Watching. Specials and OVAs still use Anime Kitsu.)</span></span>
          </label>
          <label className="flex items-start gap-2 py-1">
            <input type="radio" name="stremio-pages" className="mt-1 accent-violet-500" checked={pages === "kitsu"}
              disabled={savePages.isPending} onChange={() => savePages.mutate("kitsu")} />
            <span>Anime Kitsu pages <span className="text-ink-400">(one page per season or part, numbered like AniList. Needs a stream addon that supports Kitsu.)</span></span>
          </label>
          {savePages.error && <p className="text-rose-300">{savePages.error.message}</p>}
        </fieldset>
      )}
      {links && (
        <details className="mt-3 text-xs text-ink-400">
          <summary className="cursor-pointer">Link not working, or shared it by mistake?</summary>
          <p className="my-2">
            In Stremio, open the addon search box and paste the copied link. The link is personal: anyone who has it can
            see your lists. Making a new one stops the old one working; then install the addon again.
          </p>
          <button className="btn-outline" disabled={create.isPending} onClick={() => create.mutate(true)}>Make a new link</button>
        </details>
      )}
    </div>
  );
}
