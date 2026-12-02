import clsx from "clsx";
import { AlertTriangle, Check, FileText, GitCompareArrows, RefreshCw, RotateCcw } from "lucide-react";
import { useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import { Link, useParams } from "react-router-dom";
import remarkGfm from "remark-gfm";
import { AccBar } from "../components/charts";
import { LivePanel } from "../components/LivePanel";
import { LogViewer } from "../components/LogViewer";
import { Badge, Button, Callout, Card, CI, ErrorBox, PageHeader, SectionTitle, Spinner, StatStrip, StatusPill } from "../components/ui";
import { api, q, useApi } from "../lib/api";
import { benchLabel, compact, duration, ENGINE_LABELS, fmt, isActive, pct, when } from "../lib/format";
import { MAX_COMPARE, useStore } from "../lib/store";
import type { RunDetail as TRun } from "../lib/types";

export default function RunDetail() {
  const id = useParams()["*"] ?? "";
  const { meta, selected, toggleSelected, reloadRuns } = useStore();
  const { data: run, error, reload } = useApi<TRun>(`/api/run?${q({ id })}`, (d) => (d && isActive(d.status.state) ? 4000 : undefined));
  const [busy, setBusy] = useState(false);
  const [actionErr, setActionErr] = useState<Error | null>(null);

  if (error) return <ErrorBox error={error} />;
  if (!run) return <Spinner />;

  const active = isActive(run.status.state);
  const sel = selected.includes(run.id);
  const rescore = async () => {
    setBusy(true);
    setActionErr(null);
    try {
      await api.post("/api/run/rescore", { id: run.id });
      reload();
      reloadRuns();
    } catch (e) {
      setActionErr(e as Error);
    } finally {
      setBusy(false);
    }
  };

  const lu = Object.values(run.status.live_usage ?? {});
  const u = run.usage ?? (lu.length ? {
    requests: lu.reduce((s, x) => s + (x.requests ?? 0), 0), errors: lu.reduce((s, x) => s + (x.errors ?? 0), 0),
    input_tokens: lu.reduce((s, x) => s + (x.input_tokens ?? 0), 0), output_tokens: lu.reduce((s, x) => s + (x.output_tokens ?? 0), 0),
    reasoning_tokens: lu.reduce((s, x) => s + (x.reasoning_tokens ?? 0), 0), wall_seconds: undefined, latency_p50_s: null,
  } : null);
  const missing = Object.entries(run.scores.missing ?? {});
  const usage = run.scores.usage ?? {};
  const failed = Object.entries(run.status.engines_failed ?? {});

  return (
    <>
      <PageHeader
        back={{ to: "/runs", label: "Run history" }}
        title={<>{run.label}<StatusPill state={run.status.state} /></>}
        meta={
          <>
            <span><span className="capitalize">{run.tier}</span> tier</span>
            <span>Reasoning {run.reasoning}</span>
            {run.model && <code className="font-mono text-[12.5px]">{run.model}</code>}
            <span>{when(run.started)}</span>
          </>
        }
        actions={
          <>
            <Button size="sm" onClick={() => toggleSelected(run.id)} disabled={!sel && selected.length >= MAX_COMPARE} icon={sel ? <Check size={14} /> : <GitCompareArrows size={14} />}>
              {sel ? "In comparison" : "Compare"}
            </Button>
            {meta && !meta.read_only && (
              <>
                <Button size="sm" onClick={rescore} disabled={busy || active} icon={<RefreshCw size={14} className={clsx(busy && "animate-spin")} />}>Re-score</Button>
                {!active && run.status.state !== "done" && (
                  <Link to={`/launch?${q({ resume: run.id })}`}><Button size="sm" icon={<RotateCcw size={14} />}>Resume</Button></Link>
                )}
              </>
            )}
          </>
        }
      />
      <ErrorBox error={actionErr} />

      {active && <div className="mb-5"><LivePanel status={run.status} engines={run.engines} /></div>}

      {failed.length > 0 && (
        <div className="mb-5 space-y-2">
          {failed.map(([e, msg]) => (
            <Callout key={e}><b className="font-medium">{ENGINE_LABELS[e] ?? e} failed:</b> {msg}</Callout>
          ))}
        </div>
      )}

      <ScoreOverview run={run} />

      <StatStrip
        className="mt-5"
        items={[
          { label: "Benchmarks scored", value: Object.keys(run.benchmarks).length, sub: `Intelligence components ${run.intelligence_index_components ?? "-"}` },
          { label: "Requests", value: compact(u?.requests), sub: u?.errors ? `${u.errors} errors` : "No errors" },
          { label: "Output tokens", value: compact(u?.output_tokens), sub: u?.reasoning_tokens ? `${compact(u.reasoning_tokens)} reasoning` : `${compact(u?.input_tokens)} input` },
          { label: "Median latency", value: u?.latency_p50_s ? `${u.latency_p50_s.toFixed(1)}s` : "-", sub: "per request" },
          { label: "Wall time", value: duration(u?.wall_seconds), sub: "all engines" },
        ]}
      />

      {missing.length > 0 && (
        <div className="mt-5">
          <Callout>
            Some index components did not run, so those indexes are re-normalised over what did: {missing.map(([k, v]) => `${k === "intelligence_index" ? "Intelligence" : meta?.weights.indices[k]?.label ?? k} (${v.length} missing)`).join(", ")}.
          </Callout>
        </div>
      )}

      <SectionTitle aside="Bar: accuracy with its 95% interval. Shaded start: chance floor.">Benchmarks</SectionTitle>
      <div className="overflow-hidden rounded-xl border border-line bg-surface">
        <BenchTable run={run} />
      </div>

      {Object.keys(usage).length > 0 && (
        <>
        <SectionTitle aside="τ²-bench counts include its user simulator and judges">Tokens and latency</SectionTitle>
        <div className="mb-2 overflow-hidden rounded-xl border border-line bg-surface">
          <div className="overflow-x-auto scroll-thin">
            <table className="w-full text-[13px]">
              <thead className="border-b border-line text-[13px] text-ink-2">
                <tr>{["Engine", "Requests", "Errors", "Input", "Output", "Reasoning", "Latency p50 / p95", "Wall time"].map((h, i) => <th key={h} className={clsx("px-4 py-2.5 font-normal", i ? "text-right" : "text-left")}>{h}</th>)}</tr>
              </thead>
              <tbody className="tnum">
                {Object.entries(usage).map(([e, eu]) => (
                  <tr key={e} className="border-b border-line last:border-0">
                    <td className="px-4 py-2.5 text-left font-medium">{ENGINE_LABELS[e] ?? e}</td>
                    <td className="px-4 py-2.5 text-right">{eu.requests?.toLocaleString()}</td>
                    <td className={clsx("px-4 py-2.5 text-right", eu.errors ? "text-bad" : "text-ink-3")}>{eu.errors?.toLocaleString()}</td>
                    <td className="px-4 py-2.5 text-right">{compact(eu.input_tokens)}</td>
                    <td className="px-4 py-2.5 text-right">{compact(eu.output_tokens)}</td>
                    <td className="px-4 py-2.5 text-right">{compact(eu.reasoning_tokens)}</td>
                    <td className="px-4 py-2.5 text-right">{eu.latency_p50_s != null ? `${eu.latency_p50_s.toFixed(1)}s / ${eu.latency_p95_s?.toFixed(1)}s` : "-"}</td>
                    <td className="px-4 py-2.5 text-right">{duration(eu.wall_seconds)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
        </>
      )}

      <Logs run={run} live={active} />

      {run.report_md && (
        <details className="group mt-5 rounded-xl border border-line bg-surface">
          <summary className="flex cursor-pointer list-none items-center gap-2 px-5 py-4 text-[14px] font-semibold">
            <FileText size={15} className="text-ink-3" /> report.md
            <span className="text-[12px] font-normal text-ink-3">from the last re-score</span>
          </summary>
          <div className="prose-report border-t border-line px-5 py-4 text-sm">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{run.report_md}</ReactMarkdown>
          </div>
        </details>
      )}
    </>
  );
}

/** Headline index beside the six capability indexes, in one panel. */
function ScoreOverview({ run }: { run: TRun }) {
  const idx = Object.entries(run.indices);
  return (
    <div className="grid overflow-hidden rounded-xl border border-line bg-surface lg:grid-cols-[320px_minmax(0,1fr)]">
      <div className="border-b border-line p-8 lg:border-b-0 lg:border-r">
        <div className="label text-accent">Intelligence Index</div>
        <div className="serif tnum mt-3 text-[88px] leading-[0.9] tracking-[-0.02em] text-ink">{fmt(run.intelligence_index)}</div>
        <div className="mt-4 text-[13px] text-ink-2">
          95% CI <CI ci={run.intelligence_index_ci} />
        </div>
        <div className="mt-1 text-[13px] text-ink-2">{run.intelligence_index_components ?? "-"} components ran</div>
      </div>
      <div className="grid gap-px bg-line sm:grid-cols-2 xl:grid-cols-3">
        {idx.map(([k, v]) => (
          <div key={k} className="bg-surface px-6 py-5">
            <div className="flex items-baseline justify-between gap-2">
              <span className="truncate text-[14px] font-medium text-ink">{v.label}</span>
              <span className="fig text-[12px] text-ink-2">{v.n_components}/{v.n_components_total ?? "?"}</span>
            </div>
            <div className="mt-2 flex items-baseline gap-2.5">
              <span className="serif tnum text-[40px] leading-none text-ink">{fmt(v.score)}</span>
              <span className="text-[12px]"><CI ci={v.score_ci} /></span>
            </div>
            <div className="relative mt-3 h-1 rounded-full bg-surface-3">
              <span className="absolute inset-y-0 left-0 rounded-full bg-accent" style={{ width: `${v.score ?? 0}%` }} />
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

function BenchTable({ run }: { run: TRun }) {
  const groups = new Map<string, [string, TRun["scores"]["benchmarks"][string]][]>();
  for (const [name, b] of Object.entries(run.scores.benchmarks).sort((x, y) => x[0].localeCompare(y[0]))) {
    const e = b.engine ?? "other";
    groups.set(e, [...(groups.get(e) ?? []), [name, b]]);
  }
  const order = ["lm", "swe", "tau3", "terminal"];
  const rank = (k: string) => (order.includes(k) ? order.indexOf(k) : 99);
  const keys = [...groups.keys()].sort((a, b) => rank(a) - rank(b));
  return (
    <div className="overflow-x-auto scroll-thin">
      <table className="w-full text-[13px]">
        <thead className="border-b border-line text-[13px] text-ink-2">
          <tr>
            <th className="px-5 py-2.5 text-left font-normal">Benchmark</th>
            <th className="px-3 py-2.5 text-right font-normal">n</th>
            <th className="w-[32%] px-3 py-2.5 text-left font-normal">Accuracy</th>
            <th className="px-3 py-2.5 text-right font-normal" />
            <th className="px-3 py-2.5 text-right font-normal">Score</th>
            <th className="px-5 py-2.5 text-right font-normal">95% CI</th>
          </tr>
        </thead>
        {keys.map((g) => (
          <tbody key={g}>
            <tr>
              <td colSpan={6} className="label bg-surface-2 px-6 py-2 text-ink-2">{ENGINE_LABELS[g] ?? g}</td>
            </tr>
            {groups.get(g)!.map(([name, b]) => {
              const h = b.health;
              const bad = h && h.n ? (h.null + h.empty + h.unparsed) / h.n : 0;
              return (
                <tr key={name} className="border-t border-line first:border-0">
                  <td className="px-5 py-2.5">
                    <div className="flex items-center gap-2 text-ink">
                      {benchLabel(name)}
                      {bad > 0.05 && (
                        <span title={`${h!.null} no content, ${h!.empty} empty, ${h!.unparsed} answer not extracted (of ${h!.n})`}>
                          <Badge tone="warn"><AlertTriangle size={11} />{Math.round(bad * 100)}% unusable</Badge>
                        </span>
                      )}
                    </div>
                    <div className="font-mono text-[11px] text-ink-3">{name}</div>
                  </td>
                  <td className="fig px-3 py-2.5 text-right text-ink-3">{b.n ?? "-"}</td>
                  <td className="px-3 py-2.5"><AccBar value={b.accuracy} ci={b.accuracy_ci} floor={b.floor} /></td>
                  <td className="fig whitespace-nowrap px-3 py-2.5 text-right text-ink">
                    {pct(b.accuracy)}
                    {b.stderr ? <span className="ml-1 text-[11.5px] text-ink-3">±{(1.96 * b.stderr * 100).toFixed(1)}</span> : null}
                  </td>
                  <td className="fig px-3 py-2.5 text-right font-semibold text-ink">{fmt(b.score)}</td>
                  <td className="whitespace-nowrap px-5 py-2.5 text-right text-[12px]"><CI ci={b.score_ci} /></td>
                </tr>
              );
            })}
          </tbody>
        ))}
      </table>
    </div>
  );
}

function Logs({ run, live }: { run: TRun; live: boolean }) {
  const logs = run.logs ?? [];
  const current = run.status.current?.step?.log;
  const [path, setPath] = useState<string | null>(null);
  const chosen = path ?? current ?? logs[0]?.path ?? null;
  const groups = useMemo(() => {
    const g = new Map<string, typeof logs>();
    for (const l of logs) {
      const k = l.path.includes("/") ? l.path.split("/")[0] : "run";
      g.set(k, [...(g.get(k) ?? []), l]);
    }
    return [...g.entries()];
  }, [logs]);
  if (!logs.length) return null;
  return (
    <Card className="mt-10" title="Logs" subtitle={live ? "Follows the running step unless you pick another log" : "Engine output for each step"}>
      <div className="grid gap-4 lg:grid-cols-[240px_minmax(0,1fr)]">
        <div className="max-h-[440px] space-y-3 overflow-y-auto pr-1 scroll-thin">
          {groups.map(([g, ls]) => (
            <div key={g}>
              <div className="mb-1 px-2 text-[12px] text-ink-3">{ENGINE_LABELS[g] ?? g}</div>
              {ls.map((l) => (
                <button key={l.path} onClick={() => setPath(l.path)} className={clsx("flex w-full items-center justify-between gap-2 rounded-md px-2 py-1 text-left text-[12px]", chosen === l.path ? "bg-accent-soft text-accent" : "text-ink-2 hover:bg-surface-2")}>
                  <span className="truncate font-mono">{l.path.split("/").slice(1).join("/") || l.path}</span>
                  {l.path === current && live && <span className="pulse-dot h-1.5 w-1.5 shrink-0 rounded-full bg-accent" />}
                </button>
              ))}
            </div>
          ))}
        </div>
        <LogViewer url={chosen ? `/api/run/log?${q({ id: run.id, path: chosen })}` : null} live={live} />
      </div>
    </Card>
  );
}
