import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { CalendarDays, Clock, Film, Flame, Star, Trophy, Tv } from "lucide-react";
import { useState, type ReactNode } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import { STATUSES, statusLabel, type Tiles } from "../api/types";
import { Empty } from "../components/AnimeCard";
import { formatLabel } from "../lib/format";

const RANGES = [
  ["month", "This month"],
  ["30d", "Last 30 days"],
  ["year", "This year"],
  ["all", "All time"],
  ["custom", "Custom"],
] as const;

const STATUS_HEX: Record<string, string> = {
  watching: "#10b981",
  completed: "#0ea5e9",
  plan_to_watch: "#8b5cf6",
  on_hold: "#f59e0b",
  dropped: "#f43f5e",
};
const PALETTE = ["#8b5cf6", "#0ea5e9", "#10b981", "#f59e0b", "#f43f5e", "#ec4899", "#14b8a6", "#a3a3a3"];
const tooltipStyle = { background: "#171724", border: "1px solid #3a3a52", borderRadius: 8, fontSize: 12 };

function Panel({ title, children, className }: { title: string; children: ReactNode; className?: string }) {
  return (
    <div className={clsx("card p-4", className)}>
      <h3 className="mb-3 text-sm font-semibold text-ink-300">{title}</h3>
      {children}
    </div>
  );
}

function Big({ icon, label, value, sub }: { icon: ReactNode; label: string; value: ReactNode; sub?: ReactNode }) {
  return (
    <div className="card p-4">
      <div className="flex items-center gap-2 text-xs text-ink-400">{icon}{label}</div>
      <div className="mt-1 text-3xl font-semibold tabular-nums">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-ink-400">{sub}</div>}
    </div>
  );
}

function TileRow({ label, t }: { label: string; t: Tiles }) {
  return (
    <tr className="border-t border-ink-800">
      <td className="py-2 pr-4 text-ink-300">{label}</td>
      <td className="py-2 pr-4 text-right tabular-nums">{t.episodes}</td>
      <td className="py-2 pr-4 text-right tabular-nums">{t.hours}</td>
      <td className="py-2 pr-4 text-right tabular-nums">{t.anime_watched}</td>
      <td className="py-2 pr-4 text-right tabular-nums">{t.completed}</td>
      <td className="py-2 text-right tabular-nums">{t.started}</td>
    </tr>
  );
}

export default function StatsPage() {
  const [range, setRange] = useState<string>("month");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [metric, setMetric] = useState<"episodes" | "hours">("hours");
  const q = useQuery({
    queryKey: ["stats", range, start, end],
    queryFn: () => api.stats({ range, start: range === "custom" ? start : undefined, end: range === "custom" ? end : undefined }),
    enabled: range !== "custom" || !!start,
  });
  const d = q.data;

  return (
    <div>
      <header className="mb-5 flex flex-wrap items-center gap-3">
        <h1 className="mr-auto text-2xl font-semibold">Stats</h1>
        <div className="flex flex-wrap gap-1.5">
          {RANGES.map(([k, v]) => (
            <button key={k} className={clsx("chip", range === k && "chip-on")} onClick={() => setRange(k)}>{v}</button>
          ))}
        </div>
        {range === "custom" && (
          <div className="flex items-center gap-2">
            <input type="date" className="input w-auto" value={start} onChange={(e) => setStart(e.target.value)} />
            <span className="text-ink-400">→</span>
            <input type="date" className="input w-auto" value={end} onChange={(e) => setEnd(e.target.value)} />
          </div>
        )}
      </header>

      {range === "custom" && !start ? (
        <Empty>Pick a start date.</Empty>
      ) : q.isLoading || !d ? (
        <div className="text-ink-400">Crunching numbers…</div>
      ) : (
        <>
          <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Big icon={<Tv size={14} />} label="Episodes watched" value={d.summary.range.episodes} sub={`${d.summary.range.anime_watched} different anime`} />
            <Big icon={<Clock size={14} />} label="Hours watched" value={d.summary.range.hours} sub={`≈ ${(d.summary.range.hours / 24).toFixed(1)} days`} />
            <Big icon={<Trophy size={14} />} label="Anime completed" value={d.summary.range.completed} />
            <Big icon={<Film size={14} />} label="Anime started" value={d.summary.range.started} />
          </div>

          <div className="mb-6 grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Big icon={<Flame size={14} />} label="Current streak" value={`${d.highlights.current_streak_days}d`} sub={`Best: ${d.highlights.best_streak_days}d`} />
            <Big icon={<Tv size={14} />} label="Biggest binge" value={d.highlights.longest_binge?.episodes ?? 0}
              sub={d.highlights.longest_binge ? new Date(d.highlights.longest_binge.date + "T12:00:00").toLocaleDateString() : "—"} />
            <Big icon={<CalendarDays size={14} />} label="Favourite day" value={d.highlights.top_weekday?.day ?? "—"}
              sub={d.highlights.top_weekday ? `${d.highlights.top_weekday.episodes} episodes` : undefined} />
            <Big icon={<Star size={14} />} label="Mean score" value={d.highlights.mean_score ?? "—"} />
            <Big icon={<Clock size={14} />} label="All-time hours" value={d.summary.all_time.hours} sub={`${d.summary.all_time.episodes} episodes`} />
          </div>

          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <Panel title="Last 12 months" className="lg:col-span-2">
              <div className="mb-2 flex gap-1.5">
                {(["hours", "episodes"] as const).map((m) => (
                  <button key={m} className={clsx("chip", metric === m && "chip-on")} onClick={() => setMetric(m)}>{m === "hours" ? "Hours" : "Episodes"}</button>
                ))}
              </div>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={d.monthly}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#2a2a3d" vertical={false} />
                  <XAxis dataKey="label" stroke="#8b8ba7" fontSize={12} tickLine={false} axisLine={false} />
                  <YAxis stroke="#8b8ba7" fontSize={12} tickLine={false} axisLine={false} width={36} />
                  <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#ffffff0a" }} />
                  <Bar dataKey={metric} fill="#8b5cf6" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </Panel>

            <Panel title="Library by status">
              <ResponsiveContainer width="100%" height={200}>
                <PieChart>
                  <Pie data={d.status_distribution.filter((s) => s.count > 0)} dataKey="count" nameKey="status" innerRadius={50} outerRadius={80} paddingAngle={2}>
                    {d.status_distribution.filter((s) => s.count > 0).map((s) => <Cell key={s.status} fill={STATUS_HEX[s.status]} />)}
                  </Pie>
                  <Tooltip contentStyle={tooltipStyle} formatter={(v, n) => [v, statusLabel(n as never)]} />
                </PieChart>
              </ResponsiveContainer>
              <div className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 text-xs">
                {STATUSES.map((s) => (
                  <div key={s.value} className="flex items-center gap-1.5 text-ink-300">
                    <span className={clsx("h-2 w-2 rounded-full", s.color)} />
                    {s.label}
                    <span className="ml-auto tabular-nums text-ink-400">{d.status_distribution.find((x) => x.status === s.value)?.count ?? 0}</span>
                  </div>
                ))}
              </div>
            </Panel>

            <Panel title="Top genres (hours)" className="lg:col-span-2">
              {d.genres.length === 0 ? (
                <p className="text-sm text-ink-400">No watch time in this range yet.</p>
              ) : (
                <ResponsiveContainer width="100%" height={Math.max(160, d.genres.length * 28)}>
                  <BarChart data={d.genres} layout="vertical" margin={{ left: 20 }}>
                    <XAxis type="number" hide />
                    <YAxis type="category" dataKey="name" stroke="#b4b4c9" fontSize={12} tickLine={false} axisLine={false} width={100} />
                    <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#ffffff0a" }} />
                    <Bar dataKey="hours" radius={[0, 4, 4, 0]}>
                      {d.genres.map((g, i) => <Cell key={g.name} fill={PALETTE[i % PALETTE.length]} />)}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              )}
            </Panel>

            <Panel title="Your scores">
              <ResponsiveContainer width="100%" height={200}>
                <BarChart data={d.score_distribution}>
                  <XAxis dataKey="score" stroke="#8b8ba7" fontSize={12} tickLine={false} axisLine={false} />
                  <YAxis hide allowDecimals={false} />
                  <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#ffffff0a" }} />
                  <Bar dataKey="count" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </Panel>

            <Panel title="Day of week (episodes)">
              <ResponsiveContainer width="100%" height={180}>
                <BarChart data={d.weekday_distribution}>
                  <XAxis dataKey="day" stroke="#8b8ba7" fontSize={12} tickLine={false} axisLine={false} />
                  <YAxis hide allowDecimals={false} />
                  <Tooltip contentStyle={tooltipStyle} cursor={{ fill: "#ffffff0a" }} />
                  <Bar dataKey="episodes" fill="#0ea5e9" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </Panel>

            <Panel title="Formats">
              <div className="space-y-2">
                {d.format_distribution.length === 0 && <p className="text-sm text-ink-400">Nothing yet.</p>}
                {d.format_distribution.map((f, i) => {
                  const max = d.format_distribution[0].count;
                  return (
                    <div key={f.format} className="text-sm">
                      <div className="flex justify-between text-ink-300"><span>{formatLabel(f.format)}</span><span className="tabular-nums">{f.count}</span></div>
                      <div className="mt-1 h-1.5 rounded-full bg-ink-800">
                        <div className="h-full rounded-full" style={{ width: `${(f.count / max) * 100}%`, background: PALETTE[i % PALETTE.length] }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </Panel>

            <Panel title="Top studios (hours)">
              <div className="space-y-1.5 text-sm">
                {d.studios.length === 0 && <p className="text-ink-400">Nothing in this range.</p>}
                {d.studios.map((s) => (
                  <div key={s.name} className="flex justify-between text-ink-300"><span className="truncate">{s.name}</span><span className="tabular-nums text-ink-400">{s.hours}h</span></div>
                ))}
              </div>
            </Panel>

            <Panel title="Overview" className="lg:col-span-3">
              <div className="overflow-x-auto">
                <table className="w-full text-sm">
                  <thead className="text-xs text-ink-400">
                    <tr>
                      <th className="pb-2 text-left font-medium" />
                      <th className="pb-2 pr-4 text-right font-medium">Episodes</th>
                      <th className="pb-2 pr-4 text-right font-medium">Hours</th>
                      <th className="pb-2 pr-4 text-right font-medium">Anime</th>
                      <th className="pb-2 pr-4 text-right font-medium">Completed</th>
                      <th className="pb-2 text-right font-medium">Started</th>
                    </tr>
                  </thead>
                  <tbody>
                    <TileRow label="This month" t={d.summary.this_month} />
                    <TileRow label="This year" t={d.summary.this_year} />
                    <TileRow label="All time" t={d.summary.all_time} />
                  </tbody>
                </table>
              </div>
            </Panel>
          </div>
        </>
      )}
    </div>
  );
}
