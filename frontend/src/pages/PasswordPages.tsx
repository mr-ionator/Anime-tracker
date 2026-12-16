import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import AuthShell from "../components/AuthShell";
import { switchUser } from "../hooks/session";

const Back = () => (
  <p className="mt-4 text-center text-sm">
    <Link className="text-violet-300 hover:underline" to="/login">Back to sign in</Link>
  </p>
);

export function ForgotPasswordPage() {
  const [email, setEmail] = useState("");
  const send = useMutation({ mutationFn: () => api.forgotPassword(email) });
  return (
    <AuthShell>
      <form className="card space-y-4 p-6" onSubmit={(e: FormEvent) => { e.preventDefault(); send.mutate(); }}>
        <h2 className="text-lg font-semibold">Reset your password</h2>
        {send.isSuccess ? (
          <p className="text-sm text-emerald-300">
            If there is an account for {email}, we’ve sent it a link. It works for one hour; check your spam folder too.
          </p>
        ) : (
          <>
            <p className="text-sm text-ink-300">Enter your email and we’ll send you a link to choose a new password.</p>
            <div>
              <label className="label" htmlFor="email">Email</label>
              <input id="email" className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
            </div>
            {send.error && <p className="text-sm text-rose-300">{send.error.message}</p>}
            <button className="btn-primary w-full" disabled={send.isPending}>{send.isPending ? "Sending…" : "Send reset link"}</button>
          </>
        )}
      </form>
      <Back />
    </AuthShell>
  );
}

export function ResetPasswordPage() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [password, setPassword] = useState("");
  const reset = useMutation({
    mutationFn: () => api.resetPassword(params.get("token") ?? "", password),
    onSuccess: (user) => {
      switchUser(qc, user);
      navigate("/", { replace: true });
    },
  });
  return (
    <AuthShell>
      <form className="card space-y-4 p-6" onSubmit={(e: FormEvent) => { e.preventDefault(); reset.mutate(); }}>
        <h2 className="text-lg font-semibold">Choose a new password</h2>
        <div>
          <label className="label" htmlFor="password">New password</label>
          <input id="password" className="input" type="password" required minLength={8} value={password}
            onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
          <p className="mt-1 text-xs text-ink-400">At least 8 characters. Other devices will be signed out.</p>
        </div>
        {reset.error && <p className="text-sm text-rose-300">{reset.error.message}</p>}
        <button className="btn-primary w-full" disabled={reset.isPending}>Save password</button>
      </form>
      <Back />
    </AuthShell>
  );
}
