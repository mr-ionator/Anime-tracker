import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { UserList } from "../api/types";
import { Empty } from "../components/AnimeCard";
import { useCreateList, useLists } from "../hooks/queries";
import { LIST_COLORS } from "../lib/format";

function ColorPicker({ value, onChange }: { value: string; onChange: (c: string) => void }) {
  return (
    <div className="flex gap-1">
      {LIST_COLORS.map((c) => (
        <button key={c} onClick={() => onChange(c)} className="h-5 w-5 rounded-full ring-offset-2 ring-offset-ink-900"
          style={{ background: c, boxShadow: value === c ? `0 0 0 2px ${c}` : undefined }} aria-label={c} />
      ))}
    </div>
  );
}

function ListRow({ list, onMove, first, last }: { list: UserList; onMove: (dir: -1 | 1) => void; first: boolean; last: boolean }) {
  const qc = useQueryClient();
  const [name, setName] = useState(list.name);
  const invalidate = () => qc.invalidateQueries({ queryKey: ["lists"] });
  const update = useMutation({ mutationFn: (b: { name?: string; color?: string }) => api.updateList(list.id, b), onSuccess: invalidate });
  const remove = useMutation({
    mutationFn: () => api.deleteList(list.id),
    onSuccess: () => { invalidate(); qc.invalidateQueries({ queryKey: ["library"] }); },
  });
  return (
    <div className="flex flex-wrap items-center gap-3 px-4 py-3">
      <span className="h-3 w-3 rounded-full" style={{ background: list.color }} />
      <input className="input min-w-40 max-w-xs flex-1" value={name} onChange={(e) => setName(e.target.value)}
        onBlur={() => name.trim() && name !== list.name && update.mutate({ name: name.trim() })} />
      <ColorPicker value={list.color} onChange={(c) => update.mutate({ color: c })} />
      <Link to={`/library?list=${list.id}`} className="text-sm text-violet-300 hover:underline">{list.count} anime</Link>
      <div className="ml-auto flex items-center gap-1">
        <button className="btn-ghost px-2" disabled={first} onClick={() => onMove(-1)} title="Move up"><ArrowUp size={15} /></button>
        <button className="btn-ghost px-2" disabled={last} onClick={() => onMove(1)} title="Move down"><ArrowDown size={15} /></button>
        <button className="btn-danger px-2" title="Delete list"
          onClick={() => confirm(`Delete “${list.name}”? Anime stay in your library.`) && remove.mutate()}>
          <Trash2 size={15} />
        </button>
      </div>
      {(update.error || remove.error) && <p className="w-full text-xs text-rose-300">{(update.error || remove.error)!.message}</p>}
    </div>
  );
}

export default function ListsPage() {
  const qc = useQueryClient();
  const lists = useLists();
  const create = useCreateList();
  const [name, setName] = useState("");
  const [color, setColor] = useState(LIST_COLORS[0]);
  const reorder = useMutation({ mutationFn: api.reorderLists, onSuccess: () => qc.invalidateQueries({ queryKey: ["lists"] }) });

  const move = (idx: number, dir: -1 | 1) => {
    const ids = (lists.data ?? []).map((l) => l.id);
    const j = idx + dir;
    [ids[idx], ids[j]] = [ids[j], ids[idx]];
    reorder.mutate(ids);
  };

  return (
    <div className="max-w-4xl">
      <h1 className="mb-1 text-2xl font-semibold">Lists</h1>
      <p className="mb-6 text-sm text-ink-400">
        Custom categories on top of your watch status — “Comfort watches”, “Isekai”, “Watch with friends”… An anime can be in as many lists as you like.
      </p>

      <form className="card mb-6 flex flex-wrap items-center gap-3 p-4"
        onSubmit={async (e) => {
          e.preventDefault();
          if (!name.trim()) return;
          await create.mutateAsync({ name: name.trim(), color });
          setName("");
        }}>
        <input className="input min-w-40 max-w-xs flex-1" placeholder="New list name" value={name} onChange={(e) => setName(e.target.value)} />
        <ColorPicker value={color} onChange={setColor} />
        <button className="btn-primary" disabled={!name.trim() || create.isPending}><Plus size={15} /> Create list</button>
        {create.error && <p className="w-full text-xs text-rose-300">{create.error.message}</p>}
      </form>

      {lists.data?.length === 0 ? (
        <Empty>No lists yet.</Empty>
      ) : (
        <div className="card divide-y divide-ink-800">
          {lists.data?.map((l, i) => (
            <ListRow key={l.id} list={l} first={i === 0} last={i === lists.data!.length - 1} onMove={(d) => move(i, d)} />
          ))}
        </div>
      )}
    </div>
  );
}
