import { useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import { Segmented, Select } from "../components/ui";
import { variantKey } from "./format";
import type { RunSummary } from "./types";

export interface Filters { tier: string; reasoning: string; view: "latest" | "all" }

/** Filter state kept in the URL so views are shareable and survive reloads. */
export function useFilters(runs: RunSummary[] | null) {
  const [sp, setSp] = useSearchParams();
  const tiers = useMemo(() => {
    const count = new Map<string, number>();
    for (const r of runs ?? []) if (Object.keys(r.benchmarks ?? {}).length) count.set(r.tier, (count.get(r.tier) ?? 0) + 1);
    const order = ["standard", "full", "smoke"];
    return [...count.keys()].sort((a, b) => (order.indexOf(a) + 10) % 13 - (order.indexOf(b) + 10) % 13 || a.localeCompare(b));
  }, [runs]);
  const levels = useMemo(() => [...new Set((runs ?? []).map((r) => r.reasoning_level))].sort(), [runs]);
  const f: Filters = {
    tier: sp.get("tier") ?? (tiers.includes("standard") ? "standard" : tiers[0] ?? "standard"),
    reasoning: sp.get("reasoning") ?? "all",
    view: (sp.get("view") as Filters["view"]) ?? "latest",
  };
  const set = (patch: Partial<Filters>) => {
    const next = new URLSearchParams(sp);
    for (const [k, v] of Object.entries(patch)) next.set(k, String(v));
    setSp(next, { replace: true });
  };
  const filtered = useMemo(() => applyFilters(runs ?? [], f), [runs, f.tier, f.reasoning, f.view]); // eslint-disable-line
  return { f, set, tiers, levels, filtered };
}

export function applyFilters(runs: RunSummary[], f: Filters): RunSummary[] {
  let rs = runs.filter((r) => !r.error && r.tier === f.tier && Object.keys(r.benchmarks ?? {}).length > 0);
  if (f.reasoning !== "all") rs = rs.filter((r) => r.reasoning_level === f.reasoning);
  if (f.view === "latest") {
    const seen = new Map<string, RunSummary>();
    // newest first already; prefer the newest run that has an index
    for (const r of rs) {
      const k = variantKey(r);
      const cur = seen.get(k);
      if (!cur || (cur.intelligence_index === null && r.intelligence_index !== null)) seen.set(k, r);
    }
    rs = [...seen.values()];
  }
  return rs;
}

export function FilterBar({ f, set, tiers, levels, extra, className }: { f: Filters; set: (p: Partial<Filters>) => void; tiers: string[]; levels: string[]; extra?: React.ReactNode; className?: string }) {
  return (
    <div className={className ?? "flex flex-wrap items-center gap-2"}>
      {tiers.length > 0 && (
        <Segmented label="Tier" value={f.tier} onChange={(tier) => set({ tier })} options={tiers.map((t) => ({ value: t, label: t[0].toUpperCase() + t.slice(1) }))} />
      )}
      <Select label="Reasoning" value={f.reasoning} onChange={(reasoning) => set({ reasoning })}>
        <option value="all">All reasoning levels</option>
        {levels.map((l) => (
          <option key={l} value={l}>
            Reasoning {l}
          </option>
        ))}
      </Select>
      <Segmented tone="soft" label="Runs shown" value={f.view} onChange={(view) => set({ view })} options={[{ value: "latest", label: "Latest" }, { value: "all", label: "All runs" }]} />
      {extra}
    </div>
  );
}
