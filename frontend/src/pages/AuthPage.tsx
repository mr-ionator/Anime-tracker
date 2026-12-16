import { useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";

export default function AuthPage({ mode }: { mode: "login" | "signup" }) {
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const user = mode === "login" ? await api.login(email, password) : await api.signup(email, password, name || undefined);
      // App swaps to the signed-in routes, which redirect away from /login and /signup.
      // Navigating from here would race that swap and lose the destination.
      qc.setQueryData(["me"], user);
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-full items-center justify-center bg-[radial-gradient(ellipse_at_top,_#2e1065_0%,_#0b0b12_60%)] px-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 text-center">
          <img src="/favicon.svg" alt="" className="mx-auto mb-3 h-12 w-12" />
          <h1 className="text-2xl font-semibold">Anime Tracker</h1>
          <p className="mt-1 text-sm text-ink-400">Track, sort and discover anime, synced with Stremio.</p>
        </div>
        <form onSubmit={submit} className="card space-y-4 p-6">
          {mode === "signup" && (
            <div>
              <label className="label" htmlFor="name">Display name</label>
              <input id="name" className="input" value={name} onChange={(e) => setName(e.target.value)} placeholder="Optional" />
            </div>
          )}
          <div>
            <label className="label" htmlFor="email">Email</label>
            <input id="email" className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
          </div>
          <div>
            <label className="label" htmlFor="password">Password</label>
            <input
              id="password"
              className="input"
              type="password"
              required
              minLength={mode === "signup" ? 8 : 1}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === "signup" ? "new-password" : "current-password"}
            />
            {mode === "signup" && <p className="mt-1 text-xs text-ink-400">At least 8 characters.</p>}
          </div>
          {error && <p className="text-sm text-rose-300">{error}</p>}
          <button className="btn-primary w-full" disabled={busy}>
            {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
          </button>
        </form>
        <p className="mt-4 text-center text-sm text-ink-400">
          {mode === "login" ? (
            <>New here? <Link className="text-violet-300 hover:underline" to="/signup">Create an account</Link></>
          ) : (
            <>Have an account? <Link className="text-violet-300 hover:underline" to="/login">Sign in</Link></>
          )}
        </p>
      </div>
    </div>
  );
}
