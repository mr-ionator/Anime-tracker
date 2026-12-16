import { useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import {
  Activity,
  BarChart3,
  Compass,
  Home,
  Library,
  LogOut,
  Menu,
  Plug,
  Settings,
  Tags,
} from "lucide-react";
import { useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { User } from "../api/types";
import { useLists } from "../hooks/queries";
import Modal from "./Modal";
import { switchUser } from "../hooks/session";

const NAV = [
  { to: "/", label: "Home", icon: Home, end: true },
  { to: "/explore", label: "Explore", icon: Compass },
  { to: "/library", label: "Library", icon: Library },
  { to: "/stats", label: "Stats", icon: BarChart3 },
  { to: "/lists", label: "Lists", icon: Tags },
  { to: "/integrations", label: "Integrations", icon: Plug },
  { to: "/activity", label: "Activity", icon: Activity },
];

export default function Layout({ user }: { user: User }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const lists = useLists();
  const [more, setMore] = useState(false);

  async function logout() {
    await api.logout();
    switchUser(qc, null);
    navigate("/login");
  }

  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-ink-800 bg-ink-900/60 px-3 py-5 md:flex">
        <div className="mb-6 flex items-center gap-2 px-2">
          <img src="/favicon.svg" alt="" className="h-7 w-7" />
          <span className="text-lg font-semibold tracking-tight">Anime Tracker</span>
        </div>
        <nav className="flex flex-col gap-0.5">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                clsx(
                  "flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition",
                  isActive ? "bg-accent/15 text-violet-200" : "text-ink-300 hover:bg-ink-800 hover:text-white",
                )
              }
            >
              <Icon size={17} />
              {label}
            </NavLink>
          ))}
        </nav>
        {lists.data && lists.data.length > 0 && (
          <div className="mt-6">
            <div className="label px-3">Your lists</div>
            <div className="flex flex-col gap-0.5">
              {lists.data.map((l) => (
                <NavLink
                  key={l.id}
                  to={`/library?list=${l.id}`}
                  className="flex items-center gap-2.5 rounded-lg px-3 py-1.5 text-sm text-ink-300 hover:bg-ink-800 hover:text-white"
                >
                  <span className="h-2.5 w-2.5 rounded-full" style={{ background: l.color }} />
                  <span className="truncate">{l.name}</span>
                  <span className="ml-auto text-xs text-ink-400">{l.count}</span>
                </NavLink>
              ))}
            </div>
          </div>
        )}
        <div className="mt-auto flex items-center gap-1 border-t border-ink-800 pt-3">
          <NavLink to="/settings" className="btn-ghost flex-1 justify-start truncate text-xs">
            <Settings size={15} />
            <span className="truncate">{user.display_name || user.email || "Account"}</span>
          </NavLink>
          <button className="btn-ghost px-2" title="Sign out" onClick={logout}>
            <LogOut size={15} />
          </button>
        </div>
      </aside>

      {/* mobile nav */}
      <nav className="fixed inset-x-0 bottom-0 z-30 flex justify-around border-t border-ink-800 bg-ink-900 py-2 md:hidden">
        {NAV.slice(0, 4).map(({ to, icon: Icon, end, label }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) => clsx("flex flex-col items-center text-[10px]", isActive ? "text-violet-300" : "text-ink-400")}
          >
            <Icon size={20} />
            {label}
          </NavLink>
        ))}
        <button className="flex flex-col items-center text-[10px] text-ink-400" onClick={() => setMore(true)}>
          <Menu size={20} />
          More
        </button>
      </nav>

      {more && (
        <Modal title="More" onClose={() => setMore(false)}>
          <div className="flex flex-col gap-1">
            {[...NAV.slice(4), { to: "/settings", label: "Settings", icon: Settings }].map(({ to, label, icon: Icon }) => (
              <NavLink key={to} to={to} onClick={() => setMore(false)} className="btn-ghost justify-start py-3">
                <Icon size={18} />
                {label}
              </NavLink>
            ))}
            <button className="btn-ghost justify-start py-3" onClick={() => { setMore(false); logout(); }}>
              <LogOut size={18} />
              Sign out
            </button>
          </div>
        </Modal>
      )}

      <main className="min-w-0 flex-1 overflow-y-auto pb-20 md:pb-0">
        <div className="mx-auto max-w-7xl px-4 py-6 md:px-8">
          <Outlet />
        </div>
      </main>
    </div>
  );
}
