import clsx from "clsx";
import { Check, History, Search } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Card, CI, Empty, ErrorBox, PageHeader, Progress, Segmented, Select, Spinner, StatusPill } from "../components/ui";
import { ago, compact, duration, fmt, isActive, when } from "../lib/format";
import { MAX_COMPARE, useStore } from "../lib/store";

export default function Runs() {
  const { runs, runsError, selected, toggleSelected } = useStore();
  const [search, setSearch] = useState("");
  const [tier, setTier] = useState("all");
  const [state, setState] = useState<"all" | "active" | "complete" | "problems">("all");
  const nav = useNavigate();

  const tiers = useMemo(() => [...new Set((runs ?? []).map((r) => r.tier))].sort(), [runs]);
  const rows = useMemo(() => {
    const s = search.trim().toLowerCase();
    return (runs ?? []).filter((r) => {
      if (tier !== "all" && r.tier !== tier) return false;
      const st = r.status.state;
      if (state === "active" && !isActive(st)) return false;
      if (state === "complete" && st !== "done") return false;
      if (state === "problems" && !["done_with_errors", "stale", "cancelled", "incomplete", "error"].includes(st)) return false;
      return !s || [r.label, r.model, r.profile, r.id, r.reasoning].some((x) => x?.toLowerCase().includes(s));
    });
  }, [runs, search, tier, state]);

  if (runsError) return <ErrorBox error={runsError} />;
  if (!runs) return <Spinner />;

  return (
    <>
      <PageHeader title="Run history" subtitle={`${runs.length} runs, each re-scored with the current weights.`} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="relative">
          <Search size={15} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
          <input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search model, profile, run…" className="h-9 w-64 rounded-lg border border-line bg-surface pl-8 pr-3 text-sm outline-none placeholder:text-ink-3 focus:border-accent" />
        </div>
        <Select label="Tier" value={tier} onChange={setTier}>
          <option value="all">All tiers</option>
          {tiers.map((t) => <option key={t} value={t}>{t}</option>)}
        </Select>
        <Segmented label="State" value={state} onChange={setState} options={[{ value: "all", label: "All" }, { value: "active", label: "Running" }, { value: "complete", label: "Complete" }, { value: "problems", label: "Needs attention" }]} />
      </div>
      {!rows.length ? (
        <Empty icon={<History size={28} />} title="No matching runs" />
      ) : (
        <Card pad={false}>
          <div className="overflow-x-auto scroll-thin">
            <table className="w-full text-[13px]">
              <thead className="border-b border-line text-left text-[13px] text-ink-2">
                <tr>
                  <th className="w-10 px-3 py-2.5" />
                  <th className="px-3 py-2.5 font-normal">Model</th>
                  <th className="px-3 py-2.5 font-normal">Status</th>
                  <th className="px-3 py-2.5 text-right font-normal">Intelligence</th>
                  <th className="px-3 py-2.5 text-right font-normal">Benchmarks</th>
                  <th className="px-3 py-2.5 text-right font-normal">Requests</th>
                  <th className="px-3 py-2.5 text-right font-normal">Wall time</th>
                  <th className="px-3 py-2.5 text-right font-normal">Started</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const sel = selected.includes(r.id);
                  const active = isActive(r.status.state);
                  return (
                    <tr key={r.id} className="cursor-pointer border-b border-line last:border-0 hover:bg-surface-2" onClick={() => nav(`/runs/${r.id}`)}>
                      <td className="px-3 py-3" onClick={(e) => e.stopPropagation()}>
                        <button aria-label="Toggle comparison" disabled={!sel && selected.length >= MAX_COMPARE} onClick={() => toggleSelected(r.id)}
                          className={clsx("grid h-4 w-4 place-items-center rounded border disabled:opacity-30", sel ? "border-accent bg-accent text-accent-ink" : "border-line-strong hover:border-accent")}>
                          {sel && <Check size={11} strokeWidth={3} />}
                        </button>
                      </td>
                      <td className="px-3 py-3">
                        <div className="font-medium text-ink">{r.label}</div>
                        <div className="text-xs text-ink-3"><span className="capitalize">{r.tier}</span>, reasoning {r.reasoning_level}</div>
                      </td>
                      <td className="px-3 py-3">
                        <StatusPill state={r.status.state} />
                        {active && (
                          <div className="mt-1.5 w-32">
                            <Progress value={r.status.fraction} />
                            <div className="mt-1 truncate text-[11px] text-ink-3">{r.status.current?.step?.name ?? r.status.current?.engine ?? "starting"}</div>
                          </div>
                        )}
                      </td>
                      <td className="px-3 py-3 text-right">
                        <div className="tnum font-semibold text-ink">{fmt(r.intelligence_index)}</div>
                        <div className="text-[11px]"><CI ci={r.intelligence_index_ci} /></div>
                      </td>
                      <td className="fig px-3 py-3 text-right text-ink-2">{Object.keys(r.benchmarks ?? {}).length}</td>
                      <td className="fig px-3 py-3 text-right text-ink-2">{compact(r.usage?.requests)}</td>
                      <td className="fig px-3 py-3 text-right text-ink-2">{duration(r.usage?.wall_seconds)}</td>
                      <td className="whitespace-nowrap px-3 py-3 text-right text-ink-2" title={when(r.started)}>{ago(r.started)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </>
  );
}
