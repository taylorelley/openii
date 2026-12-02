import clsx from "clsx";
import { ScatterChart as ScatterIcon } from "lucide-react";
import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { ScatterPlot, TrendChart } from "../components/charts";
import { Card, Empty, ErrorBox, PageHeader, Segmented, Select, Spinner } from "../components/ui";
import { applyFilters, FilterBar, useFilters } from "../lib/filters";
import { benchLabel, compact, duration, fmt, pct, runName, seqColor, SERIES, shortDate, variantKey } from "../lib/format";
import { useStore } from "../lib/store";
import type { RunSummary } from "../lib/types";
import { metricValue } from "./Leaderboard";

// Six chart colours (the sixth is the grey "other")
const MAX_SERIES = 6;

const X_AXES: Record<string, { label: string; get: (r: RunSummary) => number | null | undefined; fmt: (v: number) => string; log: boolean }> = {
  output_tokens: { label: "Output tokens (whole run)", get: (r) => r.usage?.output_tokens, fmt: compact, log: true },
  total_tokens: { label: "Input + output tokens", get: (r) => (r.usage ? r.usage.input_tokens + r.usage.output_tokens : null), fmt: compact, log: true },
  latency: { label: "Median latency per request (s)", get: (r) => r.usage?.latency_p50_s, fmt: (v) => `${v.toFixed(1)}s`, log: false },
  wall: { label: "Wall time", get: (r) => r.usage?.wall_seconds, fmt: (v) => duration(v), log: true },
  requests: { label: "Requests", get: (r) => r.usage?.requests, fmt: compact, log: true },
};

export default function Analysis() {
  const { runs, meta, runsError } = useStore();
  const { f, set, tiers, levels, filtered } = useFilters(runs);
  const [metric, setMetric] = useState("intelligence_index");
  const [xKey, setXKey] = useState("output_tokens");
  const [cell, setCell] = useState<"score" | "accuracy">("score");
  const nav = useNavigate();
  const open = (id: string) => nav(`/runs/${id}`);

  const metricLabel = metric === "intelligence_index" ? "Intelligence Index" : meta?.weights.indices[metric]?.label ?? metric;
  const ax = X_AXES[xKey];

  const points = useMemo(
    () =>
      filtered
        .map((r) => ({ r, x: ax.get(r), y: metricValue(r, metric) }))
        .filter((p): p is { r: RunSummary; x: number; y: number } => typeof p.x === "number" && p.x > 0 && p.y !== null)
        .map(({ r, x, y }) => ({ id: r.id, name: runName(r), x, y, group: r.reasoning_level === "off" ? "Reasoning off" : "Reasoning on", sub: `${r.tier}, ${shortDate(r.started)}` })),
    [filtered, ax, metric],
  );
  const groups = ["Reasoning off", "Reasoning on"].filter((g) => points.some((p) => p.group === g));

  if (runsError) return <ErrorBox error={runsError} />;
  if (!runs) return <Spinner />;

  return (
    <>
      <PageHeader
        title="Analysis"
        subtitle="Capability against cost and speed, strengths by benchmark, and how scores move over time."
        actions={
          <FilterBar
            f={f}
            set={set}
            tiers={tiers}
            levels={levels}
            extra={
              <Select label="Metric" value={metric} onChange={setMetric}>
                <option value="intelligence_index">Intelligence Index</option>
                {Object.entries(meta?.weights.indices ?? {}).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </Select>
            }
          />
        }
      />
      {!filtered.length ? (
        <Empty icon={<ScatterIcon size={28} />} title="No scored runs for this filter" />
      ) : (
        <>
          <Card
            title={`${metricLabel} vs ${ax.label.toLowerCase()}`}
            subtitle="Up and to the left is better. Click a point for its report."
            actions={
              <Select label="X axis" value={xKey} onChange={setXKey}>
                {Object.entries(X_AXES).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
              </Select>
            }
          >
            {points.length ? (
              <ScatterPlot points={points} groups={groups} xLabel={ax.label} yLabel={metricLabel} xFormat={ax.fmt} logX={ax.log} quadrant="low-x" onSelect={open} />
            ) : (
              <Empty title="No token or latency data">These runs were made without the meter (<code>--no-meter</code>) or before metering existed.</Empty>
            )}
          </Card>

          <Card
            className="mt-5"
            title="Benchmark heatmap"
            subtitle={cell === "score" ? "Score per benchmark (0-100), the input to every index" : "Raw accuracy per benchmark"}
            actions={<Segmented size="sm" value={cell} onChange={setCell} options={[{ value: "score", label: "Score" }, { value: "accuracy", label: "Accuracy" }]} />}
            pad={false}
          >
            <Heatmap runs={filtered} metric={metric} cell={cell} meta={meta} onSelect={open} />
          </Card>

          <Trend runs={applyFilters(runs, { ...f, view: "all" })} metric={metric} metricLabel={metricLabel} onSelect={open} />
        </>
      )}
    </>
  );
}

function Heatmap({ runs, metric, cell, meta, onSelect }: { runs: RunSummary[]; metric: string; cell: "score" | "accuracy"; meta: ReturnType<typeof useStore>["meta"]; onSelect: (id: string) => void }) {
  const order: string[] = [];
  for (const c of meta?.weights.intelligence_index.components ?? []) for (const b of c.benchmarks) if (!order.includes(b)) order.push(b);
  for (const ix of Object.values(meta?.weights.indices ?? {})) for (const c of ix.components) for (const b of c.benchmarks) if (!order.includes(b)) order.push(b);
  const present = new Set(runs.flatMap((r) => Object.keys(r.benchmarks)));
  const cols = [...order.filter((b) => present.has(b)), ...[...present].filter((b) => !order.includes(b)).sort()];
  const rows = [...runs].sort((a, b) => (metricValue(b, metric) ?? -1) - (metricValue(a, metric) ?? -1));
  return (
    <div className="overflow-x-auto scroll-thin">
      <table className="w-full border-separate border-spacing-[3px] px-3 pb-2 text-[12px]">
        <thead>
          <tr>
            <th className="sticky left-0 z-10 min-w-[170px] bg-surface px-2 text-left align-bottom text-xs font-medium text-ink-2">Model</th>
            {cols.map((c) => (
              <th key={c} className="h-28 w-12 min-w-12 align-bottom font-medium text-ink-2">
                <div className="mx-auto w-4 whitespace-nowrap text-left text-[11px] [writing-mode:vertical-rl] rotate-180" title={c}>{benchLabel(c)}</div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className="sticky left-0 z-10 bg-surface px-2 py-1">
                <button onClick={() => onSelect(r.id)} className="max-w-[200px] truncate text-left font-medium text-ink hover:text-accent">{runName(r)}</button>
              </td>
              {cols.map((c) => {
                const b = r.benchmarks[c];
                const v = b ? (cell === "score" ? b.score : b.accuracy * 100) : null;
                const { bg, fg } = seqColor(v);
                return (
                  <td key={c} className={clsx("h-8 rounded-md text-center fig", !b && "border border-dashed border-line")} style={{ background: bg, color: fg }}
                    title={b ? `${runName(r)}: ${benchLabel(c)}\naccuracy ${pct(b.accuracy)}${b.n ? ` (n=${b.n})` : ""}\nscore ${fmt(b.score)}` : `${benchLabel(c)}: not run`}>
                    {v === null ? "" : v.toFixed(0)}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex items-center gap-2 px-5 pb-4 text-[11px] text-ink-3">
        <span>0</span>
        <span className="h-2 w-40 rounded" style={{ background: "linear-gradient(90deg, color-mix(in srgb, var(--accent) 3%, transparent), color-mix(in srgb, var(--accent) 45%, transparent))" }} />
        <span>100</span>
        <span className="ml-3">dashed: not run</span>
      </div>
    </div>
  );
}

function Trend({ runs, metric, metricLabel, onSelect }: { runs: RunSummary[]; metric: string; metricLabel: string; onSelect: (id: string) => void }) {
  // stable colour per model setup: by order of first appearance (oldest first)
  const variants = useMemo(() => {
    const m = new Map<string, { key: string; name: string; runs: RunSummary[] }>();
    for (const r of [...runs].reverse()) {
      if (metricValue(r, metric) === null) continue;
      const k = variantKey(r);
      if (!m.has(k)) m.set(k, { key: k, name: runName(r), runs: [] });
      m.get(k)!.runs.push(r);
    }
    return [...m.values()];
  }, [runs, metric]);
  // colour slots stay with a model setup while it is shown (removing one
  // never repaints the others)
  const [picked, setPicked] = useState<(string | null)[] | null>(null);
  const defaults = [...variants].sort((a, b) => b.runs.length - a.runs.length).slice(0, 5).map((v) => v.key);
  const slots = (picked ?? defaults).map((k) => (k && variants.some((v) => v.key === k) ? k : null)).slice(0, MAX_SERIES);
  const active = slots.filter((k): k is string => !!k);
  const slotOf = (k: string) => slots.indexOf(k);
  const colorOf = (k: string) => SERIES[slotOf(k)];
  const toggle = (k: string) => {
    const next = [...slots];
    const i = next.indexOf(k);
    if (i >= 0) next[i] = null;
    else {
      const free = next.indexOf(null);
      if (free >= 0) next[free] = k;
      else if (next.length < MAX_SERIES) next.push(k);
    }
    setPicked(next);
  };

  const rows = useMemo(() => {
    const out: Record<string, number | string | null>[] = [];
    variants.forEach((v) => {
      const i = slots.indexOf(v.key);
      if (i < 0) return;
      for (const r of v.runs) out.push({ t: new Date(r.started).getTime(), [`v${i}`]: metricValue(r, metric), __id: r.id });
    });
    return out.sort((a, b) => (a.t as number) - (b.t as number));
  }, [variants, slots.join("|"), metric]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!variants.length) return null;
  return (
    <Card className="mt-5" title={`${metricLabel} over time`} subtitle="Every run of each model setup, to catch regressions. Pick up to 6.">
      <div className="mb-4 flex flex-wrap gap-1.5">
        {variants.map((v) => {
          const on = active.includes(v.key);
          return (
            <button key={v.key} disabled={!on && active.length >= MAX_SERIES}
              onClick={() => toggle(v.key)}
              className={clsx("flex items-center gap-1.5 rounded-md border px-2 py-1 text-xs transition-colors disabled:opacity-40", on ? "border-line-strong bg-surface text-ink" : "border-dashed border-line text-ink-3 hover:text-ink")}>
              {on && <span className="h-0.5 w-3 rounded" style={{ background: colorOf(v.key) }} />}
              {v.name}
              <span className="text-ink-3">{v.runs.length}</span>
            </button>
          );
        })}
      </div>
      {active.length ? (
        <TrendChart rows={rows} series={active.map((k) => ({ key: `v${slotOf(k)}`, name: variants.find((v) => v.key === k)!.name, color: colorOf(k) }))} onSelect={onSelect} />
      ) : (
        <div className="py-10 text-center text-sm text-ink-3">Pick a model setup above.</div>
      )}
    </Card>
  );
}
