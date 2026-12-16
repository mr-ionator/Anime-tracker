import type { ReactNode } from "react";

/** Centered card layout shared by the signed-out pages. */
export default function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-full items-center justify-center bg-[radial-gradient(ellipse_at_top,_#2e1065_0%,_#0b0b12_60%)] px-4 py-8">
      <div className="w-full max-w-sm">
        <div className="mb-8 text-center">
          <img src="/favicon.svg" alt="" className="mx-auto mb-3 h-12 w-12" />
          <h1 className="text-2xl font-semibold">Anime Tracker</h1>
          <p className="mt-1 text-sm text-ink-400">Track, sort and discover anime, synced with Stremio.</p>
        </div>
        {children}
      </div>
    </div>
  );
}
