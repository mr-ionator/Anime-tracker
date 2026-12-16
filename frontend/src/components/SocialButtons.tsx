import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { api } from "../api/client";

const Badge = ({ color, children }: { color: string; children: ReactNode }) => (
  <span className="flex h-5 w-7 items-center justify-center rounded text-[10px] font-bold text-white" style={{ background: color }}>
    {children}
  </span>
);

const GoogleMark = () => (
  <svg viewBox="0 0 48 48" className="h-5 w-7" aria-hidden>
    <path fill="#EA4335" d="M24 9.5c3.5 0 6.7 1.2 9.2 3.6l6.8-6.8C35.9 2.4 30.5 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.2C12.4 13.7 17.7 9.5 24 9.5z" />
    <path fill="#4285F4" d="M46.5 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.7c-.6 3-2.3 5.5-4.8 7.2l7.7 6c4.5-4.2 6.9-10.3 6.9-17.7z" />
    <path fill="#FBBC05" d="M10.5 28.6a14.5 14.5 0 0 1 0-9.2l-7.900-6.200a24 24 0 0 0 0 21.600l7.900-6.200z" />
    <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.7-6c-2.2 1.5-4.9 2.3-8.2 2.3-6.3 0-11.6-4.2-13.5-9.9l-7.9 6.2C6.5 42.6 14.6 48 24 48z" />
  </svg>
);

const PROVIDERS = [
  { id: "google", name: "Google", mark: <GoogleMark /> },
  { id: "anilist", name: "AniList", mark: <Badge color="#02a9ff">AL</Badge> },
  { id: "mal", name: "MyAnimeList", mark: <Badge color="#2e51a2">MAL</Badge> },
] as const;

export default function SocialButtons({ mode, onUnavailable }: { mode: "login" | "signup"; onUnavailable: (message: string) => void }) {
  const options = useQuery({ queryKey: ["auth-options"], queryFn: api.authOptions, staleTime: Infinity });
  const o = options.data;
  // A live site only offers what is set up; in development all three show, to make missing setup obvious.
  const shown = PROVIDERS.filter((p) => o && (o[p.id] || o.development));
  if (!shown.length) return null;
  return (
    <>
      <div className="space-y-2">
        {shown.map((p) => (
          <button key={p.id} type="button" className="btn-outline w-full"
            onClick={() => {
              if (!o![p.id]) return onUnavailable(`${p.name} sign-in needs its API keys added on the server first.`);
              window.location.href = `/api/auth/oauth/${p.id}/start`;
            }}>
            {p.mark}
            {mode === "signup" ? "Sign up" : "Continue"} with {p.name}
          </button>
        ))}
      </div>
      {mode === "signup" && <p className="mt-2 text-center text-xs text-ink-400">AniList and MyAnimeList import your list automatically.</p>}
      <div className="my-4 flex items-center gap-3 text-xs text-ink-400">
        <span className="h-px flex-1 bg-ink-700" /> or with email <span className="h-px flex-1 bg-ink-700" />
      </div>
    </>
  );
}
