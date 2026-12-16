import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import DeleteAccount from "../components/DeleteAccount";
import { openTutorial } from "../components/Tutorial";
import { useMe } from "../hooks/queries";

const ZONES: string[] = (Intl as unknown as { supportedValuesOf?: (k: string) => string[] }).supportedValuesOf?.("timeZone") ?? ["UTC"];

export default function SettingsPage() {
  const qc = useQueryClient();
  const me = useMe();
  const user = me.data!;
  const [name, setName] = useState(user.display_name ?? "");
  const save = useMutation({
    mutationFn: api.updateMe,
    onSuccess: (u) => {
      qc.setQueryData(["me"], u);
      qc.invalidateQueries({ queryKey: ["stats"] });
      qc.invalidateQueries({ queryKey: ["home"] });
    },
  });

  return (
    <div className="max-w-2xl">
      <h1 className="mb-6 text-2xl font-semibold">Settings</h1>
      <div className="card space-y-5 p-5">
        <div>
          <label className="label">Email</label>
          <div className="text-sm text-ink-300">{user.email ?? "No email (you sign in with AniList or MyAnimeList)"} · <span className="capitalize">{user.plan}</span> plan</div>
        </div>
        <div>
          <label className="label" htmlFor="dn">Display name</label>
          <input id="dn" className="input" value={name} onChange={(e) => setName(e.target.value)}
            onBlur={() => name !== (user.display_name ?? "") && save.mutate({ display_name: name })} />
        </div>
        <div>
          <label className="label" htmlFor="tz">Timezone</label>
          <select id="tz" className="input" value={user.timezone} onChange={(e) => save.mutate({ timezone: e.target.value })}>
            {!ZONES.includes(user.timezone) && <option value={user.timezone}>{user.timezone}</option>}
            {ZONES.map((z) => <option key={z} value={z}>{z}</option>)}
          </select>
          <p className="mt-1 text-xs text-ink-400">Used for monthly stats, streaks and “this month” boundaries.</p>
        </div>
        <label className="flex items-center gap-3 text-sm">
          <input type="checkbox" className="h-4 w-4 accent-violet-500" checked={user.settings.auto_complete !== false}
            onChange={(e) => save.mutate({ settings: { ...user.settings, auto_complete: e.target.checked } })} />
          Automatically mark an anime Completed when I watch the last episode
        </label>
        {save.error && <p className="text-sm text-rose-300">{save.error.message}</p>}
        {save.isSuccess && <p className="text-sm text-emerald-300">Saved.</p>}
        <div className="border-t border-ink-800 pt-5">
          <button className="btn-outline" onClick={openTutorial}>Replay tutorial</button>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-ink-800 pt-5">
          <Link className="text-sm text-violet-300 hover:underline" to="/privacy">Privacy policy</Link>
          <DeleteAccount />
        </div>
      </div>
    </div>
  );
}
