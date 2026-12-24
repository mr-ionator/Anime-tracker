export type Status = "watching" | "completed" | "plan_to_watch" | "on_hold" | "dropped";

export const STATUSES: { value: Status; label: string; color: string }[] = [
  { value: "watching", label: "Watching", color: "bg-emerald-500" },
  { value: "completed", label: "Completed", color: "bg-sky-500" },
  { value: "plan_to_watch", label: "Plan to watch", color: "bg-violet-500" },
  { value: "on_hold", label: "On hold", color: "bg-amber-500" },
  { value: "dropped", label: "Dropped", color: "bg-rose-500" },
];

export const statusLabel = (s: Status) => STATUSES.find((x) => x.value === s)?.label ?? s;

export interface User {
  id: number;
  /** null for accounts created with AniList or MyAnimeList */
  email: string | null;
  has_password: boolean;
  display_name: string | null;
  plan: string;
  timezone: string;
  settings: { auto_complete?: boolean; title_language?: "english" | "romaji"; stremio_pages?: "stremio" | "kitsu" };
}

export interface Anime {
  id: number;
  mal_id: number | null;
  title: string;
  title_romaji: string | null;
  title_english: string | null;
  title_native: string | null;
  poster: string | null;
  color: string | null;
  banner: string | null;
  description: string | null;
  episodes: number | null;
  episode_duration: number | null;
  format: string | null;
  airing_status: string | null;
  season: string | null;
  season_year: number | null;
  genres: string[];
  tags: { name: string; rank: number }[];
  studios: string[];
  average_score: number | null;
  popularity: number | null;
  next_airing: { episode: number; airingAt: number } | null;
  /** Set on MyAnimeList results: MAL's own score (0-10) and rank. */
  mal_score?: number | null;
  rank?: number | null;
  entry?: EntrySummary | null;
}

export interface EntrySummary {
  id: number;
  status: Status;
  progress: number;
  score: number | null;
  list_ids: number[];
}

export interface Entry {
  id: number;
  anime_id: number;
  status: Status;
  progress: number;
  score: number | null;
  notes: string | null;
  started_at: string | null;
  completed_at: string | null;
  last_watched_at: string | null;
  updated_at: string | null;
  source: string;
  list_ids: number[];
  anime: Anime;
}

export interface UserList {
  id: number;
  name: string;
  color: string;
  position: number;
  count: number;
}

export interface RecCard {
  anime_id: number;
  reason: string;
  score: number;
  kind?: string;
  anime: Anime;
}

export interface Tiles {
  episodes: number;
  hours: number;
  completed: number;
  started: number;
  anime_watched: number;
  in_library?: number;
}

export interface HomeData {
  continue_watching: Entry[];
  airing: Entry[];
  recommendations: RecCard[];
  continue_story: RecCard[];
  top_genres: [string, number][];
  recs_stale: boolean;
  recs_computed_at: string | null;
  stats: { this_month: Tiles; all_time: Tiles; streak: number };
  stremio: { connected: boolean; last_sync_at: string | null; last_error: string | null; unmatched: number };
}

export interface StatsData {
  range_key: string;
  range_start: string | null;
  range_end: string;
  summary: { range: Tiles; this_month: Tiles; this_year: Tiles; all_time: Tiles };
  monthly: { month: string; label: string; episodes: number; hours: number }[];
  genres: { name: string; hours: number }[];
  studios: { name: string; hours: number }[];
  status_distribution: { status: Status; count: number }[];
  score_distribution: { score: number; count: number }[];
  format_distribution: { format: string; count: number }[];
  weekday_distribution: { day: string; episodes: number }[];
  highlights: {
    current_streak_days: number;
    best_streak_days: number;
    longest_binge: { date: string; episodes: number } | null;
    top_weekday: { day: string; episodes: number } | null;
    mean_score: number | null;
  };
}

export interface ExploreFilters {
  genres: string[];
  tags: { name: string; category: string }[];
  formats: string[];
  statuses: string[];
  seasons: string[];
  sorts: string[];
}

export interface ExploreSection {
  key: string;
  title: string;
  filters: Record<string, string | number>;
  items: Anime[];
}

export interface SearchResult {
  items: Anime[];
  page: number;
  has_next: boolean;
  total: number | null;
  notice?: string | null;
}

export type CatalogSource = "anilist" | "mal";

export interface IntegrationInfo {
  provider: "stremio" | "anilist" | "mal";
  configured: boolean;
  connected: boolean;
  username: string | null;
  last_sync_at: string | null;
  last_error: string | null;
  pending_pushes: number;
  unmatched: number | null;
}

export interface StremioItem {
  id: number;
  stremio_id: string;
  name: string | null;
  type: string | null;
  poster: string | null;
  season: number | null;
  episode: number | null;
  last_watched_at: string | null;
  match_status: string;
  anime: Anime | null;
}

export interface ActivityEvent {
  id: number;
  kind: string;
  source: string;
  message: string;
  created_at: string;
  url?: string | null;
  anime: Anime | null;
}

export interface AnimeDetail {
  anime: Anime;
  entry: Entry | null;
  relations: { kind: string; anime: Anime }[];
  recommendations: Anime[];
}

export interface AuthOptions {
  google: boolean;
  anilist: boolean;
  mal: boolean;
  password_reset: boolean;
  development: boolean;
  support_email: string;
}

export interface NowPlaying {
  anime: Anime;
  episode: number;
  position_s: number;
  position_at: string;
  duration_s: number;
  episode_duration_s: number;
  paused: boolean;
  /** Episodes after this one that can be watched now; null if unknown. */
  remaining_episodes: number | null;
  remaining_kind: "season" | "aired";
  server_time: string;
}

export type AddonStatus =
  | { installed: false }
  | { installed: true; last_used_at: string | null; manifest_url: string; install_url: string; web_install_url: string };
