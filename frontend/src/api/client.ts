import type {
  ActivityEvent,
  AnimeDetail,
  AddonStatus,
  AuthOptions,
  NowPlaying,
  CatalogSource,
  Entry,
  ExploreFilters,
  ExploreSection,
  HomeData,
  IntegrationInfo,
  RecCard,
  SearchResult,
  StatsData,
  Status,
  StremioItem,
  User,
  UserList,
} from "./types";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method,
    credentials: "include",
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    let msg = res.statusText;
    if (data?.detail) {
      msg = typeof data.detail === "string" ? data.detail : data.detail.map((d: { msg: string }) => d.msg).join(", ");
    }
    throw new ApiError(res.status, msg);
  }
  return data as T;
}

const get = <T>(p: string) => request<T>("GET", p);
const post = <T>(p: string, b?: unknown) => request<T>("POST", p, b ?? {});
const patch = <T>(p: string, b: unknown) => request<T>("PATCH", p, b);
const put = <T>(p: string, b: unknown) => request<T>("PUT", p, b);
const del = (p: string) => request<void>("DELETE", p);

export function qs(params: Record<string, unknown>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, String(x)));
    else sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export interface EntryPatch {
  status?: Status;
  progress?: number;
  score?: number | null;
  clear_score?: boolean;
  notes?: string;
  list_ids?: number[];
  started_at?: string;
  completed_at?: string;
}

export const api = {
  // auth
  me: () => get<User>("/auth/me"),
  login: (email: string, password: string) => post<User>("/auth/login", { email, password }),
  signup: (email: string, password: string, display_name?: string) =>
    post<User>("/auth/signup", {
      email,
      password,
      display_name,
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    }),
  logout: () => post<void>("/auth/logout"),
  authOptions: () => get<AuthOptions>("/auth/options"),
  forgotPassword: (email: string) => post("/auth/forgot", { email }),
  resetPassword: (token: string, password: string) => post<User>("/auth/reset", { token, password }),
  deleteAccount: () => post<void>("/auth/delete-account", { confirm: "DELETE" }),
  stremioLink: () => post<{ code: string; link: string }>("/integrations/stremio/link"),
  stremioLinkCheck: (code: string) => post<{ connected: boolean }>("/integrations/stremio/link/check", { code }),
  updateMe: (b: Partial<Pick<User, "display_name" | "timezone" | "settings">>) => patch<User>("/auth/me", b),

  // library
  library: (p: { status?: string; list_id?: number; q?: string; sort?: string }) =>
    get<{ entries: Entry[]; counts: Record<string, number> }>(`/library${qs(p)}`),
  addEntry: (b: { anime_id: number; status: Status; list_ids?: number[]; progress?: number }) =>
    post<Entry>("/library", b),
  bulkAdd: (b: { anime_ids: number[]; status?: Status; list_ids?: number[] }) =>
    post<{ added: number; updated: number }>("/library/bulk", b),
  updateEntry: (id: number, b: EntryPatch) => patch<Entry>(`/library/${id}`, b),
  increment: (id: number) => post<Entry>(`/library/${id}/increment`),
  deleteEntry: (id: number) => del(`/library/${id}`),

  // lists
  lists: () => get<UserList[]>("/lists"),
  createList: (name: string, color: string) => post<UserList>("/lists", { name, color }),
  updateList: (id: number, b: { name?: string; color?: string }) => patch<UserList>(`/lists/${id}`, b),
  deleteList: (id: number) => del(`/lists/${id}`),
  reorderLists: (ids: number[]) => post("/lists/reorder", { ids }),

  // explore / anime
  exploreFilters: () => get<ExploreFilters>("/explore/filters"),
  exploreSections: (source: CatalogSource) => get<ExploreSection[]>(`/explore/sections${qs({ source })}`),
  exploreSearch: (p: Record<string, unknown>) => get<SearchResult>(`/explore/search${qs(p)}`),
  anime: (id: number) => get<AnimeDetail>(`/anime/${id}`),

  // insights
  home: () => get<HomeData>("/home"),
  stats: (p: { range: string; start?: string; end?: string }) => get<StatsData>(`/stats${qs(p)}`),
  recommendations: () => get<{ recommendations: RecCard[]; continue_story: RecCard[]; stale: boolean }>("/recommendations"),
  refreshRecommendations: () => post<{ recommendations: RecCard[] }>("/recommendations/refresh"),
  dismissRec: (animeId: number) => post<void>(`/recommendations/${animeId}/dismiss`),
  activity: (before?: number) => get<ActivityEvent[]>(`/activity${qs({ before })}`),

  // integrations
  integrations: () => get<IntegrationInfo[]>("/integrations"),
  addonStatus: () => get<AddonStatus>("/integrations/stremio/addon"),
  addonCreate: (renew: boolean) => post<AddonStatus>(`/integrations/stremio/addon${renew ? "?renew=true" : ""}`),
  nowPlaying: () => get<NowPlaying | null>("/now-playing"),
  connectStremio: (auth_key: string) => put<{ connected: boolean; username: string }>("/integrations/stremio", { auth_key }),
  syncStremio: () =>
    post<{ checked: number; changed: number; updated: string[]; unmatched: number }>("/integrations/stremio/sync"),
  disconnect: (provider: string) => del(`/integrations/${provider}`),
  oauthUrl: (provider: string) => get<{ url: string }>(`/integrations/${provider}/connect`),
  trackerSync: (provider: string) => post<{ updated: number }>(`/integrations/${provider}/sync`),
  importList: (provider: "anilist" | "mal") => post(`/integrations/${provider}/import`),
  stremioItems: (status: string) => get<StremioItem[]>(`/stremio/items${qs({ status })}`),
  matchItem: (id: number, anime_id: number, episode_offset = 0) =>
    post(`/stremio/items/${id}/match`, { anime_id, episode_offset }),
  ignoreItem: (id: number, ignored = true) => post(`/stremio/items/${id}/ignore${qs({ ignored: String(ignored) })}`),
};
