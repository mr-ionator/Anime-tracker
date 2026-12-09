import clsx from "clsx";
import { Check, Plus } from "lucide-react";
import { type MouseEvent, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { STATUSES, type Anime, type Status } from "../api/types";
import { useAddEntry, useCreateList, useLists, useUpdateEntry } from "../hooks/queries";
import { LIST_COLORS } from "../lib/format";

/** Popover to pick a status and any number of custom lists for an anime. */
export function QuickAddPanel({ anime, onDone }: { anime: Anime; onDone?: () => void }) {
  const lists = useLists();
  const add = useAddEntry();
  const update = useUpdateEntry();
  const createList = useCreateList();
  const entry = anime.entry;
  const [status, setStatus] = useState<Status>(entry?.status ?? "plan_to_watch");
  const [selected, setSelected] = useState<number[]>(entry?.list_ids ?? []);
  const [newList, setNewList] = useState("");
  const busy = add.isPending || update.isPending;

  function toggle(id: number) {
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  }

  async function createAndSelect() {
    const name = newList.trim();
    if (!name) return;
    const color = LIST_COLORS[(lists.data?.length ?? 0) % LIST_COLORS.length];
    const l = await createList.mutateAsync({ name, color });
    setSelected((s) => [...s, l.id]);
    setNewList("");
  }

  async function save() {
    if (entry) await update.mutateAsync({ id: entry.id, status, list_ids: selected });
    else await add.mutateAsync({ anime_id: anime.id, status, list_ids: selected });
    onDone?.();
  }

  return (
    <div className="w-64 space-y-3 p-3" onClick={(e) => e.stopPropagation()}>
      <div>
        <div className="label">Status</div>
        <div className="grid grid-cols-2 gap-1">
          {STATUSES.map((s) => (
            <button
              key={s.value}
              onClick={() => setStatus(s.value)}
              className={clsx(
                "flex items-center gap-1.5 rounded-md px-2 py-1.5 text-left text-xs",
                status === s.value ? "bg-accent/20 text-violet-100" : "text-ink-300 hover:bg-ink-800",
              )}
            >
              <span className={clsx("h-2 w-2 rounded-full", s.color)} />
              {s.label}
            </button>
          ))}
        </div>
      </div>
      <div>
        <div className="label">Lists</div>
        <div className="max-h-40 space-y-0.5 overflow-y-auto">
          {lists.data?.map((l) => (
            <button
              key={l.id}
              onClick={() => toggle(l.id)}
              className="flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-xs text-ink-300 hover:bg-ink-800"
            >
              <span
                className={clsx(
                  "flex h-4 w-4 items-center justify-center rounded border",
                  selected.includes(l.id) ? "border-transparent" : "border-ink-600",
                )}
                style={selected.includes(l.id) ? { background: l.color } : undefined}
              >
                {selected.includes(l.id) && <Check size={11} className="text-white" />}
              </span>
              {l.name}
            </button>
          ))}
        </div>
        <div className="mt-1.5 flex gap-1">
          <input
            className="input py-1 text-xs"
            placeholder="New list…"
            value={newList}
            onChange={(e) => setNewList(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && createAndSelect()}
          />
          <button className="btn-outline px-2 py-1" onClick={createAndSelect} disabled={!newList.trim()}>
            <Plus size={14} />
          </button>
        </div>
      </div>
      <button className="btn-primary w-full" onClick={save} disabled={busy}>
        {entry ? "Save" : "Add to library"}
      </button>
      {(add.error || update.error) && <p className="text-xs text-rose-300">{(add.error || update.error)!.message}</p>}
    </div>
  );
}

export function QuickAddButton({ anime, compact = false }: { anime: Anime; compact?: boolean }) {
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!pos) return;
    const onDoc = (e: globalThis.MouseEvent) => {
      const t = e.target as Node;
      if (!panelRef.current?.contains(t) && !btnRef.current?.contains(t)) setPos(null);
    };
    const onScroll = (e: Event) => {
      if (!panelRef.current?.contains(e.target as Node)) setPos(null);
    };
    document.addEventListener("mousedown", onDoc);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      document.removeEventListener("mousedown", onDoc);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [pos]);

  function toggle(e: MouseEvent) {
    e.preventDefault();
    e.stopPropagation();
    if (pos) return setPos(null);
    const r = btnRef.current!.getBoundingClientRect();
    const width = 264;
    const height = 400;
    const left = Math.max(8, Math.min(r.right - width, window.innerWidth - width - 8));
    const top = r.bottom + 6 + height > window.innerHeight ? Math.max(8, r.top - height - 6) : r.bottom + 6;
    setPos({ top, left });
  }

  const inLib = !!anime.entry;
  return (
    <>
      <button
        ref={btnRef}
        onClick={toggle}
        className={clsx(
          compact ? "h-8 w-8 rounded-full p-0" : "btn",
          "flex items-center justify-center shadow-lg backdrop-blur",
          inLib ? "bg-emerald-500/90 text-white hover:bg-emerald-500" : "bg-black/60 text-white hover:bg-accent-strong",
        )}
        title={inLib ? "Edit status & lists" : "Add to library"}
      >
        {inLib ? <Check size={16} /> : <Plus size={16} />}
        {!compact && (inLib ? "In library" : "Add to library")}
      </button>
      {pos &&
        createPortal(
          <div
            ref={panelRef}
            style={{ top: pos.top, left: pos.left }}
            className="fixed z-50 rounded-xl border border-ink-600 bg-ink-850 shadow-2xl"
          >
            <QuickAddPanel anime={anime} onDone={() => setPos(null)} />
          </div>,
          document.body,
        )}
    </>
  );
}
