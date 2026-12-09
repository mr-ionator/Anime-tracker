export function timeAgo(iso: string | null | undefined): string {
  if (!iso) return "never";
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 60) return "just now";
  const m = Math.round(s / 60);
  if (m < 60) return `${m}m ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.round(h / 24);
  if (d < 30) return `${d}d ago`;
  return new Date(iso).toLocaleDateString();
}

export function untilAiring(unix: number): string {
  const s = unix - Date.now() / 1000;
  if (s <= 0) return "airing now";
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  return d > 0 ? `in ${d}d ${h}h` : `in ${h}h ${Math.floor((s % 3600) / 60)}m`;
}

export const formatLabel = (f: string | null | undefined) =>
  !f ? "" : f === "TV_SHORT" ? "TV Short" : f.length <= 3 ? f : f.charAt(0) + f.slice(1).toLowerCase();

export const titleCase = (s: string) => s.charAt(0) + s.slice(1).toLowerCase().replace(/_/g, " ");

export const LIST_COLORS = ["#8b5cf6", "#f43f5e", "#f59e0b", "#10b981", "#0ea5e9", "#ec4899", "#14b8a6", "#a3a3a3"];
