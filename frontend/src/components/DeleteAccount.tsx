import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import { switchUser } from "../hooks/session";
import Modal from "./Modal";

export default function DeleteAccount() {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const remove = useMutation({
    mutationFn: api.deleteAccount,
    onSuccess: () => switchUser(qc, null),
  });
  return (
    <>
      <button className="btn-danger" onClick={() => setOpen(true)}>Delete account</button>
      {open && (
        <Modal title="Delete your account?" onClose={() => setOpen(false)}>
          <p className="text-sm text-ink-300">
            This permanently erases your library, lists, watch history and connections. It cannot be undone.
            Your AniList, MyAnimeList and Stremio accounts are not affected.
          </p>
          <label className="label mt-4" htmlFor="confirm-delete">Type DELETE to confirm</label>
          <input id="confirm-delete" className="input" value={typed} onChange={(e) => setTyped(e.target.value)} autoCapitalize="characters" />
          {remove.error && <p className="mt-2 text-sm text-rose-300">{remove.error.message}</p>}
          <div className="mt-4 flex justify-end gap-2">
            <button className="btn-outline" onClick={() => setOpen(false)}>Keep my account</button>
            <button className="btn-primary" disabled={typed.trim() !== "DELETE" || remove.isPending} onClick={() => remove.mutate()}>
              Delete forever
            </button>
          </div>
        </Modal>
      )}
    </>
  );
}
