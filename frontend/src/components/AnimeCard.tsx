import clsx from "clsx";
import { Star, X } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { STATUSES, type Anime } from "../api/types";
import { formatLabel } from "../lib/format";
import { QuickAddButton } from "./QuickAdd";

interface Props {
  anime: Anime;
  reason?: string;
  footer?: ReactNode;
  selectable?: boolean;
  selected?: boolean;
  onSelect?: () => void;
  onDismiss?: () => void;
  width?: string;
}

export function Poster({ anime, className }: { anime: Anime; className?: string }) {
  return anime.poster ? (
    <img src={anime.poster} alt="" loading="lazy" className={clsx("object-cover", className)} />
  ) : (
    <div className={clsx("flex items-center justify-center bg-ink-800 text-xs text-ink-400", className)}>No image</div>
  );
}

export default function AnimeCard({ anime, reason, footer, selectable, selected, onSelect, onDismiss, width }: Props) {
  const status = anime.entry ? STATUSES.find((s) => s.value === anime.entry!.status) : null;
  return (
    <div className={clsx("group relative shrink-0", width)}>
      <Link
        to={`/anime/${anime.id}`}
        onClick={(e) => {
          if (selectable) {
            e.preventDefault();
            onSelect?.();
          }
        }}
        className={clsx(
          "block overflow-hidden rounded-xl border bg-ink-900 transition",
          selected ? "border-accent ring-2 ring-accent" : "border-ink-800 hover:border-ink-600",
        )}
      >
        <div className="relative aspect-[2/3] overflow-hidden">
          <Poster anime={anime} className="h-full w-full transition duration-300 group-hover:scale-[1.03]" />
          <div className="absolute inset-x-0 bottom-0 h-24 bg-gradient-to-t from-black/90 to-transparent" />
          {(anime.mal_score != null || anime.average_score != null) && (
            <span className="absolute left-2 top-2 flex items-center gap-1 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] font-medium text-amber-300">
              <Star size={11} fill="currentColor" />
              {anime.mal_score != null ? anime.mal_score.toFixed(2) : `${anime.average_score}%`}
              {anime.rank != null && <span className="text-ink-300">· #{anime.rank}</span>}
            </span>
          )}
          {status && (
            <span className="absolute bottom-2 left-2 flex items-center gap-1.5 rounded-md bg-black/70 px-1.5 py-0.5 text-[11px] text-white">
              <span className={clsx("h-1.5 w-1.5 rounded-full", status.color)} />
              {status.label}
              {anime.entry!.progress > 0 && ` · ${anime.entry!.progress}${anime.episodes ? `/${anime.episodes}` : ""}`}
            </span>
          )}
          {selectable && (
            <span
              className={clsx(
                "absolute right-2 top-2 h-5 w-5 rounded-full border-2",
                selected ? "border-accent bg-accent" : "border-white/70 bg-black/40",
              )}
            />
          )}
        </div>
        <div className="p-2.5">
          <div className="line-clamp-2 min-h-10 text-sm font-medium leading-5">{anime.title}</div>
          <div className="mt-1 truncate text-[11px] text-ink-400">
            {[formatLabel(anime.format), anime.season_year, anime.episodes ? `${anime.episodes} eps` : null]
              .filter(Boolean)
              .join(" · ")}
          </div>
          {reason && <div className="mt-1.5 line-clamp-2 text-[11px] text-violet-300">{reason}</div>}
          {footer}
        </div>
      </Link>
      {!selectable && (
        <div className="absolute right-2 top-2 opacity-100 transition md:opacity-0 md:group-hover:opacity-100">
          <QuickAddButton anime={anime} compact />
        </div>
      )}
      {onDismiss && (
        <button
          onClick={onDismiss}
          title="Not interested"
          className="absolute right-11 top-2 flex h-8 w-8 items-center justify-center rounded-full bg-black/60 text-white opacity-100 transition hover:bg-rose-600 md:opacity-0 md:group-hover:opacity-100"
        >
          <X size={15} />
        </button>
      )}
    </div>
  );
}

export function CardGrid({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-2 gap-4 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6">{children}</div>;
}

export function Row({ title, action, children }: { title: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="mb-9">
      <div className="mb-3 flex items-end justify-between gap-3">
        <h2 className="text-lg font-semibold">{title}</h2>
        {action}
      </div>
      <div className="scroll-row">{children}</div>
    </section>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="card w-full px-6 py-10 text-center text-sm text-ink-400">{children}</div>;
}
