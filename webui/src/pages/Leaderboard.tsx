import clsx from "clsx";
import { ArrowDown, ArrowRight, ArrowUp, Check, Play, Trophy } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { RunBars, type MBar } from "../components/RunBars";
import { Button, Card, Empty, ErrorBox, Segmented, SectionTitle, Spinner } from "../components/ui";
import { useFilters } from "../lib/filters";
import { ago, compact, fmt, isActive, runName, shortDate } from "../lib/format";
import { MAX_COMPARE, useStore } from "../lib/store";
import type { Meta, RunSummary } from "../lib/types";

export const metricValue = (r: RunSummary, m: string) => (m === "intelligence_index" ? r.intelligence_index : r.indices?.[m]?.score ?? null);
export const metricCI = (r: RunSummary, m: string) => (m === "intelligence_index" ? r.intelligence_index_ci : r.indices?.[m]?.score_ci ?? null);
export const metricName = (meta: Meta | null, m: string) => (m === "intelligence_index" ? "Intelligence Index" : meta?.weights.indices[m]?.label ?? m);

const SLOTS = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)"];

export default function Leaderboard() {
  const { runs, meta, runsError, selected, toggleSelected } = useStore();
  const { f, set, tiers, levels, filtered } = useFilters(runs);
  const [metric, setMetric] = useState("intelligence_index");

  // ranked by the Intelligence Index; the top five keep one colour each in
  // every chart (colour follows the model), the rest are chart-6 grey
  const byII = useMemo(() => filtered.filter((r) => r.intelligence_index !== null).sort((a, b) => b.intelligence_index! - a.intelligence_index!), [filtered]);
  const colorOf = useMemo(() => {
    const m = new Map<string, string>();
    byII.slice(0, SLOTS.length).forEach((r, i) => m.set(r.id, SLOTS[i]));
    return (id: string) => m.get(id) ?? "var(--s6)";
  }, [byII]);

  if (runsError) return <ErrorBox error={runsError} />;
  if (!runs) return <Spinner />;
  if (!runs.length)
    return (
      <Empty icon={<Trophy size={28} />} title="No results yet" action={meta && !meta.read_only ? <Link to="/launch"><Button variant="primary" icon={<Play size={14} />}>New run</Button></Link> : undefined}>
        Runs under <code className="fig text-[13px]">results/</code> appear here. Start one here or with <code className="fig text-[13px]">bin/run</code>.
      </Empty>
    );

  const chart = (key: "ii" | "tokens" | "latency"): MBar[] => {
    const get = (r: RunSummary) => (key === "ii" ? r.intelligence_index : key === "tokens" ? r.usage?.output_tokens ?? null : r.usage?.latency_p50_s ?? null);
    const fmtv = (v: number) => (key === "ii" ? fmt(v, 0) : key === "tokens" ? compact(v) : v.toFixed(1));
    return filtered
      .filter((r) => (get(r) ?? 0) > 0)
      .sort((a, b) => (key === "ii" ? get(b)! - get(a)! : get(a)! - get(b)!))
      .slice(0, 8)
      .map((r) => ({ id: r.id, name: runName(r), value: get(r)!, label: fmtv(get(r)!), color: colorOf(r.id) }));
  };
  const charts = [
    { title: "Intelligence", sub: "Index score · higher is better", swatch: "var(--s1)", bars: chart("ii") },
    { title: "Output tokens", sub: "Tokens generated per run · lower is better", swatch: "var(--s2)", bars: chart("tokens") },
    { title: "Latency", sub: "Median seconds per request · lower is better", swatch: "var(--s4)", bars: chart("latency") },
  ];

  return (
    <>
      <Hero runs={runs} ranked={byII} />

      <div className="mb-6 flex flex-wrap items-center justify-between gap-4">
        {tiers.length > 0 && (
          <Segmented label="Tier" value={f.tier} onChange={(tier) => set({ tier })} options={tiers.map((t) => ({ value: t, label: t[0].toUpperCase() + t.slice(1) }))} />
        )}
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3 text-[13px] text-ink-2">
          {levels.length > 1 && (
            <span className="flex items-center gap-2.5">
              Reasoning
              <Segmented tone="soft" size="sm" label="Reasoning" value={f.reasoning} onChange={(reasoning) => set({ reasoning })} options={[{ value: "all", label: "All" }, ...levels.map((l) => ({ value: l, label: l[0].toUpperCase() + l.slice(1) }))]} />
            </span>
          )}
          <span className="flex items-center gap-2.5">
            Runs
            <Segmented tone="soft" size="sm" label="Runs shown" value={f.view} onChange={(view) => set({ view })} options={[{ value: "latest", label: "Latest" }, { value: "all", label: "All" }]} />
          </span>
        </div>
      </div>

      <section className="grid gap-6 [grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr))]">
        {charts.map((c) => (
          <Card key={c.title} title={c.title} subtitle={c.sub} swatch={c.swatch}>
            {c.bars.length ? <RunBars bars={c.bars} /> : <div className="grid h-[226px] place-items-center text-[13px] text-ink-2">No data for these runs</div>}
          </Card>
        ))}
      </section>

      <SectionTitle aside={`Tick up to ${MAX_COMPARE} to compare`}>Capability indexes</SectionTitle>
      <Matrix runs={byII.length ? byII : filtered} metric={metric} setMetric={setMetric} meta={meta} selected={selected} toggle={toggleSelected} />

      <Features runs={runs} readOnly={!!meta?.read_only} />
    </>
  );
}

function Hero({ runs, ranked }: { runs: RunSummary[]; ranked: RunSummary[] }) {
  const done = runs.filter((r) => !isActive(r.status.state) && Object.keys(r.benchmarks ?? {}).length);
  const newest = done[0];
  const running = runs.find((r) => isActive(r.status.state));
  const [a, b] = ranked;
  const lead = a && b && a.intelligence_index !== null && b.intelligence_index !== null ? a.intelligence_index - b.intelligence_index : null;
  const clear = a?.intelligence_index_ci && b?.intelligence_index_ci ? a.intelligence_index_ci[0] > b.intelligence_index_ci[1] : null;
  const items: { label: string; to: string; title: string; body: string }[] = [];
  if (running)
    items.push({ label: "Running", to: `/runs/${running.id}`, title: runName(running), body: `${Math.round((running.status.fraction ?? 0) * 100)}% done on the ${running.tier} tier${running.status.current?.step ? `, now ${running.status.current.step.name}` : ""}.` });
  if (newest)
    items.push({ label: "New", to: `/runs/${newest.id}`, title: runName(newest), body: `Scored ${ago(newest.started)} on the ${newest.tier} tier${newest.intelligence_index !== null ? `, Intelligence ${fmt(newest.intelligence_index)}` : ""}.` });
  if (a && items.length < 2)
    items.push({ label: "Leader", to: `/runs/${a.id}`, title: runName(a), body: lead !== null ? `Ahead by ${fmt(lead)} points. ${clear ? "The 95% intervals do not overlap." : "The 95% intervals overlap, so the order may not hold."}` : "The only scored setup so far." });

  return (
    <section className="flex flex-wrap justify-between gap-12 pb-20">
      <div className="min-w-0 flex-[1_1_560px]">
        <div className="label inline-flex items-center gap-2 rounded-full bg-accent-soft px-3.5 py-1.5 text-accent-strong">Local benchmarks · re-scored on every view</div>
        <h1 className="serif mt-6 text-[52px] leading-[0.98] tracking-[-0.02em] text-ink sm:text-[72px] xl:text-[88px] xl:leading-[0.95]">
          Clear answers about <span className="italic text-accent">every</span> model you run.
        </h1>
        <p className="mt-6 max-w-[540px] text-[18px] leading-7 text-ink-2">Compare intelligence, verbosity and speed across the models you evaluate, with a confidence interval on every score.</p>
        <div className="mt-8 flex flex-wrap gap-3">
          <Link to="/compare" className="inline-flex h-12 items-center rounded-full bg-accent px-6 text-[15px] font-semibold text-accent-ink transition-colors hover:bg-accent-strong">Compare runs</Link>
          <Link to="/analysis" className="inline-flex h-12 items-center rounded-full border border-line px-6 text-[15px] font-semibold text-ink transition-colors hover:bg-surface-2">Explore analysis</Link>
        </div>
      </div>
      {items.length > 0 && (
        <aside className="flex min-w-[280px] flex-[0_1_380px] flex-col">
          {items.map((it) => (
            <Link key={it.label} to={it.to} className="block border-b border-line py-5 text-ink transition-colors hover:text-accent">
              <div className="label text-accent">{it.label}</div>
              <div className="mt-1.5 text-[17px] font-semibold">{it.title}</div>
              <div className="mt-1 text-[14px] leading-5 text-ink-2">{it.body}</div>
            </Link>
          ))}
        </aside>
      )}
    </section>
  );
}

function Features({ runs, readOnly }: { runs: RunSummary[]; readOnly: boolean }) {
  const recent = runs.slice(0, 4);
  return (
    <section className="mt-20 grid gap-6 [grid-template-columns:repeat(auto-fit,minmax(min(340px,100%),1fr))]">
      {readOnly ? (
        <Feature to="/analysis" bg="var(--navy)" labelColor="var(--navy-label)" bodyColor="var(--navy-body)" title="Analysis" body="Intelligence against tokens and latency, a benchmark heatmap and trends over time." />
      ) : (
        <Feature to="/launch" bg="var(--navy)" labelColor="var(--navy-label)" bodyColor="var(--navy-body)" title="New run" body="Pick a profile and tier. Results appear here once they are scored." />
      )}
      <Feature to="/compare" bg="#1F5FE0" labelColor="#E8F0FE" bodyColor="#FFFFFF" title="Compare runs" body="Up to six runs side by side, with a significance test on every difference." />
      <div className="rounded-[20px] border border-line bg-surface-2 p-8">
        <div className="flex items-center justify-between">
          <div className="serif text-[30px] leading-9">Recent activity</div>
          <Link to="/runs" className="text-[14px] font-semibold text-accent hover:text-accent-strong">View all</Link>
        </div>
        <ul className="mt-5 flex flex-col gap-4">
          {recent.map((r) => {
            const live = isActive(r.status.state);
            return (
              <li key={r.id}>
                <Link to={`/runs/${r.id}`} className="group flex gap-3">
                  <span className={clsx("mt-1.5 h-2 w-2 flex-none rounded-full bg-accent", live && "pulse-dot")} />
                  <span>
                    <span className="block text-[12px] text-ink-2">{live ? `Running · ${Math.round((r.status.fraction ?? 0) * 100)}%` : `${r.tier[0].toUpperCase() + r.tier.slice(1)} run · ${shortDate(r.started)}`}</span>
                    <span className="block text-[15px] font-medium text-ink group-hover:text-accent">{runName(r)}</span>
                  </span>
                </Link>
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}

function Feature({ to, bg, labelColor, bodyColor, title, body }: { to: string; bg: string; labelColor: string; bodyColor: string; title: string; body: string }) {
  return (
    <Link to={to} className="group flex min-h-[260px] flex-col justify-between rounded-[20px] p-8 text-white" style={{ background: bg }}>
      <div>
        <div className="label" style={{ color: labelColor }}>Tool</div>
        <div className="serif mt-3 text-[44px] leading-none">{title}</div>
      </div>
      <div className="text-[15px] leading-[22px]" style={{ color: bodyColor }}>
        {body} <ArrowRight size={15} className="inline transition-transform group-hover:translate-x-0.5" />
      </div>
    </Link>
  );
}

/** Every index in one table: cells tinted by score (one hue), the best value
 * per column in bold. */
function Matrix({ runs, metric, setMetric, meta, selected, toggle }: {
  runs: RunSummary[]; metric: string; setMetric: (m: string) => void; meta: Meta | null; selected: string[]; toggle: (id: string) => void;
}) {
  const [sort, setSort] = useState<{ key: string; desc: boolean } | null>(null);
  const nav = useNavigate();
  const indexKeys = meta ? Object.keys(meta.weights.indices) : [];
  const key = sort?.key ?? metric;
  const desc = sort ? sort.desc : true;
  const val = (r: RunSummary, k: string): number | string | null =>
    k === "name" ? runName(r).toLowerCase() : k === "started" ? r.started : k === "tokens" ? r.usage?.output_tokens ?? null : k === "latency" ? r.usage?.latency_p50_s ?? null : metricValue(r, k);
  const rows = [...runs].sort((a, b) => {
    const x = val(a, key), y = val(b, key);
    if (x === null) return 1;
    if (y === null) return -1;
    const c = x < y ? -1 : x > y ? 1 : 0;
    return desc ? -c : c;
  });
  const cols = ["intelligence_index", ...indexKeys];
  const best = Object.fromEntries(cols.map((c) => [c, Math.max(...runs.map((r) => metricValue(r, c) ?? -1))]));
  const click = (k: string) => {
    if (cols.includes(k)) {
      setMetric(k);
      setSort(null);
    } else setSort((s) => ({ key: k, desc: s?.key === k ? !s.desc : k !== "name" }));
  };
  const short = (k: string) => (k === "intelligence_index" ? "Intelligence" : (meta?.weights.indices[k]?.label ?? k).replace(" & Accounting", "").replace(" & Medical", ""));
  const H = ({ k, children, right = true }: { k: string; children: React.ReactNode; right?: boolean }) => (
    <th className={clsx("whitespace-nowrap px-3 py-3.5 font-normal", right && "text-right")}>
      <button className={clsx("inline-flex items-center gap-1 transition-colors hover:text-ink", key === k ? "font-semibold text-ink" : "text-ink-2")} onClick={() => click(k)}>
        {children}
        {key === k && (desc ? <ArrowDown size={12} /> : <ArrowUp size={12} />)}
      </button>
    </th>
  );
  return (
    <div className="overflow-hidden rounded-xl border border-line bg-surface">
      <div className="overflow-x-auto scroll-thin">
        <table className="w-full text-[14px]">
          <thead className="border-b border-line text-left text-[13px]">
            <tr>
              <th className="w-10 py-3.5 pl-6 pr-1" />
              <H k="name" right={false}>Model</H>
              {cols.map((c) => <H key={c} k={c}>{short(c)}</H>)}
              <H k="tokens">Output tokens</H>
              <H k="latency">Latency p50</H>
              <H k="started">Date</H>
              <th className="w-10" />
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const sel = selected.includes(r.id);
              return (
                <tr key={r.id} className={clsx("group cursor-pointer border-b border-line last:border-0", sel ? "bg-accent-soft" : "hover:bg-surface-2")} onClick={() => nav(`/runs/${r.id}`)}>
                  <td className="py-2.5 pl-6 pr-1" onClick={(e) => e.stopPropagation()}>
                    <button
                      aria-label={sel ? "Remove from comparison" : "Add to comparison"}
                      disabled={!sel && selected.length >= MAX_COMPARE}
                      onClick={() => toggle(r.id)}
                      className={clsx("grid h-[18px] w-[18px] place-items-center rounded-[6px] border transition-colors disabled:opacity-30", sel ? "border-accent bg-accent text-accent-ink" : "border-line-strong bg-surface hover:border-accent")}
                    >
                      {sel && <Check size={12} strokeWidth={3} />}
                    </button>
                  </td>
                  <td className={clsx("sticky left-0 z-[1] whitespace-nowrap px-3 py-2.5 max-sm:shadow-[1px_0_0_var(--line)]", sel ? "bg-accent-soft" : "bg-surface group-hover:bg-surface-2")}>
                    <div className="font-medium text-ink">{r.label}</div>
                    <div className="text-[12.5px] text-ink-2">{r.reasoning_level !== "off" ? `Reasoning ${r.reasoning_level}` : "No reasoning"}</div>
                  </td>
                  {cols.map((c) => {
                    const v = metricValue(r, c);
                    return (
                      <td key={c} className="px-1 py-1.5 text-right">
                        <span
                          className={clsx("fig ml-auto block w-[4.75rem] rounded-[6px] px-2.5 py-1.5 text-[13px]", v !== null && v === best[c] ? "font-bold text-ink" : "text-ink")}
                          style={{ background: v === null ? undefined : `color-mix(in srgb, var(--accent) ${Math.round(3 + (v / 100) * 32)}%, transparent)` }}
                        >
                          {fmt(v)}
                        </span>
                      </td>
                    );
                  })}
                  <td className="fig px-3 py-2.5 text-right text-[13px] text-ink-2">{compact(r.usage?.output_tokens)}</td>
                  <td className="fig px-3 py-2.5 text-right text-[13px] text-ink-2">{r.usage?.latency_p50_s ? `${r.usage.latency_p50_s.toFixed(1)}s` : "-"}</td>
                  <td className="whitespace-nowrap px-3 py-2.5 text-right text-[13px] text-ink-2">{shortDate(r.started)}</td>
                  <td className="pr-5 text-ink-2 opacity-0 transition-opacity group-hover:opacity-100"><ArrowRight size={15} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
