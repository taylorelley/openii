import clsx from "clsx";
import { Activity, GitCompareArrows, History, Moon, Play, ScatterChart, Sun, Trophy, X } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { isActive, runName } from "../lib/format";
import { useStore } from "../lib/store";
import { Button } from "./ui";

const NAV = [
  { to: "/", label: "Leaderboards", icon: Trophy, end: true },
  { to: "/analysis", label: "Analysis", icon: ScatterChart },
  { to: "/compare", label: "Compare", icon: GitCompareArrows },
  { to: "/runs", label: "History", icon: History },
  { to: "/monitor", label: "Monitor", icon: Activity },
];

function ThemeToggle() {
  const [theme, setTheme] = useState<string | undefined>(() => document.documentElement.dataset.theme);
  const dark = theme ? theme === "dark" : window.matchMedia("(prefers-color-scheme: dark)").matches;
  useEffect(() => {
    if (theme) document.documentElement.dataset.theme = theme;
  }, [theme]);
  return (
    <button
      aria-label={dark ? "Switch to light theme" : "Switch to dark theme"}
      className="grid h-11 w-11 place-items-center rounded-full border border-line bg-surface text-ink transition-colors hover:bg-surface-2"
      onClick={() => {
        const next = dark ? "light" : "dark";
        try {
          localStorage.setItem("openii-theme", next);
        } catch {
          /* ignore */
        }
        setTheme(next);
      }}
    >
      {dark ? <Sun size={18} strokeWidth={1.8} /> : <Moon size={18} strokeWidth={1.8} />}
    </button>
  );
}

function CompareTray() {
  const { selected, runs, toggleSelected, setSelected } = useStore();
  const nav = useNavigate();
  const loc = useLocation();
  if (!selected.length || loc.pathname === "/compare" || loc.pathname === "/launch") return null;
  const byId = new Map((runs ?? []).map((r) => [r.id, r]));
  return (
    <div className="fixed inset-x-0 bottom-4 z-30 flex justify-center px-4">
      <div className="flex max-w-full items-center gap-2 overflow-x-auto rounded-full border border-line bg-surface p-1.5 pl-5 shadow-float scroll-thin">
        <span className="shrink-0 text-[13px] font-medium text-ink-2">Compare</span>
        {selected.map((id, i) => {
          const r = byId.get(id);
          return (
            <span key={id} className="flex shrink-0 items-center gap-1.5 rounded-full bg-surface-2 py-1.5 pl-3 pr-1.5 text-[13px] text-ink">
              <span className="h-2 w-2 rounded-sm" style={{ background: `var(--s${i + 1})` }} />
              <span className="max-w-[140px] truncate">{r ? runName(r) : id}</span>
              <button aria-label="Remove" onClick={() => toggleSelected(id)} className="rounded p-0.5 text-ink-3 hover:bg-surface-3 hover:text-ink">
                <X size={12} />
              </button>
            </span>
          );
        })}
        <Button size="sm" variant="ghost" onClick={() => setSelected([])}>Clear</Button>
        <Button size="sm" variant="primary" disabled={selected.length < 2} onClick={() => nav(`/compare?ids=${selected.map(encodeURIComponent).join(",")}`)} icon={<GitCompareArrows size={14} />}>
          Compare {selected.length}
        </Button>
      </div>
    </div>
  );
}

function Logo() {
  return (
    <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
      <rect width="28" height="28" rx="8" fill="var(--accent)" />
      <path d="M7 19 L12 12 L16 16 L21 9" stroke="var(--accent-ink)" strokeWidth="2.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const { meta, runs } = useStore();
  const loc = useLocation();
  const live = (runs ?? []).filter((r) => isActive(r.status.state)).length;
  return (
    <div className="min-h-screen">
      <div className="mx-auto max-w-[1344px] px-5 lg:px-12">
        <header className="flex flex-wrap items-center justify-between gap-4 py-6">
          <Link to="/" className="flex items-center gap-2.5 text-ink">
            <Logo />
            <span className="serif text-[26px] leading-none">OpenII</span>
          </Link>
          <nav aria-label="Main" className="order-3 flex w-full gap-1 overflow-x-auto rounded-full border border-line bg-surface-2 p-1 scroll-thin lg:order-none lg:w-auto">
            {NAV.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.end}
                className={({ isActive }: { isActive: boolean }) =>
                  clsx(
                    "flex shrink-0 items-center gap-1.5 rounded-full px-4 py-2 text-[14px] font-medium transition-colors",
                    isActive ? "bg-ink text-bg" : "text-ink hover:bg-surface-3",
                  )
                }
              >
                {n.label}
                {n.to === "/monitor" && live > 0 && (
                  <span className="fig rounded-full bg-accent px-1.5 text-[11px] leading-[18px] text-accent-ink">{live}</span>
                )}
              </NavLink>
            ))}
          </nav>
          <div className="flex items-center gap-2">
            <ThemeToggle />
            {meta && !meta.read_only && loc.pathname !== "/launch" && (
              <Link to="/launch" className="inline-flex h-11 items-center gap-1.5 rounded-full bg-accent px-5 text-[14px] font-semibold text-accent-ink transition-colors hover:bg-accent-strong">
                <Play size={14} /> New run
              </Link>
            )}
          </div>
        </header>
        <main key={loc.pathname} className="page-enter pb-20 pt-10 lg:pt-16">{children}</main>
        <footer className="mb-10 flex flex-wrap items-center justify-between gap-6 border-t border-line pt-8 text-[14px] text-ink-2">
          <span className="serif text-[22px] text-ink">OpenII</span>
          <nav aria-label="Footer" className="flex flex-wrap gap-6">
            {NAV.slice(1).map((n) => <Link key={n.to} to={n.to} className="hover:text-ink">{n.label}</Link>)}
            {meta?.read_only && <span>Read-only</span>}
          </nav>
        </footer>
      </div>
      <CompareTray />
    </div>
  );
}
