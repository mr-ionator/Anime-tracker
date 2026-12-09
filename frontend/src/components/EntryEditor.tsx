import clsx from "clsx";
import { Minus, Plus, Trash2 } from "lucide-react";
import { useEffect, useState } from "react";
import { STATUSES, type Entry, type Status } from "../api/types";
import { useDeleteEntry, useLists, useUpdateEntry } from "../hooks/queries";

export default function EntryEditor({ entry, onDeleted }: { entry: Entry; onDeleted?: () => void }) {
  const update = useUpdateEntry();
  const remove = useDeleteEntry();
  const lists = useLists();
  const [notes, setNotes] = useState(entry.notes ?? "");
  const total = entry.anime.episodes;

  useEffect(() => setNotes(entry.notes ?? ""), [entry.id, entry.notes]);

  const save = (b: Parameters<typeof update.mutate>[0]) => update.mutate(b);
  const setProgress = (p: number) => save({ id: entry.id, progress: Math.max(0, total ? Math.min(total, p) : p) });

  return (
    <div className="space-y-5">
      <div>
        <div className="label">Status</div>
        <div className="flex flex-wrap gap-1.5">
          {STATUSES.map((s) => (
            <button
              key={s.value}
              onClick={() => save({ id: entry.id, status: s.value as Status })}
              className={clsx("chip", entry.status === s.value && "chip-on")}
            >
              <span className={clsx("h-2 w-2 rounded-full", s.color)} /> {s.label}
            </button>
          ))}
        </div>
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        <div>
          <div className="label">Progress</div>
          <div className="flex items-center gap-2">
            <button className="btn-outline px-2" onClick={() => setProgress(entry.progress - 1)} disabled={entry.progress <= 0}>
              <Minus size={15} />
            </button>
            <input
              key={entry.progress}
              className="input w-20 text-center"
              type="number"
              min={0}
              max={total ?? undefined}
              defaultValue={entry.progress}
              onBlur={(e) => {
                const v = parseInt(e.target.value, 10);
                if (!Number.isNaN(v) && v !== entry.progress) setProgress(v);
              }}
            />
            <span className="text-sm text-ink-400">/ {total ?? "?"}</span>
            <button className="btn-outline px-2" onClick={() => setProgress(entry.progress + 1)} disabled={!!total && entry.progress >= total}>
              <Plus size={15} />
            </button>
          </div>
          {total ? (
            <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-ink-700">
              <div className="h-full bg-accent" style={{ width: `${Math.min(100, (entry.progress / total) * 100)}%` }} />
            </div>
          ) : null}
        </div>
        <div>
          <div className="label">Your score</div>
          <div className="flex flex-wrap gap-1">
            {Array.from({ length: 10 }, (_, i) => i + 1).map((n) => (
              <button
                key={n}
                onClick={() => save(entry.score === n ? { id: entry.id, clear_score: true } : { id: entry.id, score: n })}
                className={clsx(
                  "h-8 w-8 rounded-md text-sm",
                  entry.score && n <= entry.score ? "bg-amber-500 text-black" : "bg-ink-800 text-ink-300 hover:bg-ink-700",
                )}
              >
                {n}
              </button>
            ))}
          </div>
        </div>
      </div>

      <div>
        <div className="label">Lists</div>
        <div className="flex flex-wrap gap-1.5">
          {lists.data?.map((l) => {
            const on = entry.list_ids.includes(l.id);
            return (
              <button
                key={l.id}
                className={clsx("chip", on && "chip-on")}
                style={on ? { borderColor: l.color, background: `${l.color}22` } : undefined}
                onClick={() =>
                  save({ id: entry.id, list_ids: on ? entry.list_ids.filter((x) => x !== l.id) : [...entry.list_ids, l.id] })
                }
              >
                <span className="h-2 w-2 rounded-full" style={{ background: l.color }} />
                {l.name}
              </button>
            );
          })}
          {lists.data?.length === 0 && <span className="text-sm text-ink-400">No lists yet — create one on the Lists page.</span>}
        </div>
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        <div>
          <div className="label">Started</div>
          <input
            type="date"
            className="input"
            defaultValue={entry.started_at?.slice(0, 10) ?? ""}
            onChange={(e) => e.target.value && save({ id: entry.id, started_at: e.target.value })}
          />
        </div>
        <div>
          <div className="label">Completed</div>
          <input
            type="date"
            className="input"
            defaultValue={entry.completed_at?.slice(0, 10) ?? ""}
            onChange={(e) => e.target.value && save({ id: entry.id, completed_at: e.target.value })}
          />
        </div>
      </div>

      <div>
        <div className="label">Notes</div>
        <textarea
          className="input min-h-20"
          value={notes}
          placeholder="Thoughts, where you left off, who recommended it…"
          onChange={(e) => setNotes(e.target.value)}
          onBlur={() => notes !== (entry.notes ?? "") && save({ id: entry.id, notes })}
        />
      </div>

      <div className="flex items-center justify-between">
        <span className="text-xs text-ink-400">
          {update.isPending ? "Saving…" : update.isError ? <span className="text-rose-300">{update.error.message}</span> : "Changes save automatically"}
        </span>
        <button
          className="btn-danger"
          onClick={async () => {
            if (!confirm(`Remove ${entry.anime.title} from your library?`)) return;
            await remove.mutateAsync(entry.id);
            onDeleted?.();
          }}
        >
          <Trash2 size={15} /> Remove
        </button>
      </div>
    </div>
  );
}
