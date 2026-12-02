import clsx from "clsx";
import { ArrowDown, ArrowUp, GitCompareArrows, Minus, Plus, X } from "lucide-react";
import { useEffect, useMemo } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { GroupedBars, RadarCompare } from "../components/charts";
import { Callout, Card, Empty, ErrorBox, PageHeader, Select, Spinner } from "../components/ui";
import { q, useApi } from "../lib/api";
import { benchLabel, fmt, runName, SERIES, shortDate } from "../lib/format";
import { MAX_COMPARE, useStore } from "../lib/store";
import type { Compare as TCompare, CompareCell, RunSummary } from "../lib/types";

export default function Compare() {
  const [sp, setSp] = useSearchParams();
  const { runs, selected, setSelected } = useStore();
  const urlIds = (sp.get("ids") ?? "").split(",").filter(Boolean);
  const ids = urlIds.length ? urlIds : selected;

  // keep the tray and the URL in step
  useEffect(() => {
    if (urlIds.length && urlIds.join(",") !== selected.join(",")) setSelected(urlIds);
    else if (!urlIds.length && selected.length) setSp({ ids: selected.join(",") }, { replace: true });
  }, [sp]); // eslint-disable-line react-hooks/exhaustive-deps

  const setIds = (next: string[]) => {
    setSelected(next);
    setSp(next.length ? { ids: next.join(",") } : {}, { replace: true });
  };

  const { data, error } = useApi<TCompare>(ids.length >= 2 ? `/api/compare?${q({ ids: ids.join(",") })}` : null);
  const byId = useMemo(() => new Map((runs ?? []).map((r) => [r.id, r])), [runs]);
  const candidates = (runs ?? []).filter((r) => !ids.includes(r.id) && Object.keys(r.benchmarks ?? {}).length);

  const series = (data?.runs ?? []).map((r, i) => ({ key: `r${i}`, name: runName(r) + (dupName(data!.runs, r) ? ` (${shortDate(r.started)})` : ""), color: SERIES[i] }));

  return (
    <>
      <PageHeader title="Compare" subtitle="Runs side by side against the first one. Differences larger than 1.96 combined standard errors are marked significant; about one row in 20 is flagged by chance." />

      <div className="mb-6 flex flex-wrap items-center gap-2">
        {ids.map((id, i) => {
          const r = byId.get(id);
          return (
            <span key={id} className="flex items-center gap-2 rounded-full border border-line bg-surface py-2 pl-4 pr-2 text-[14px]">
              <span className="h-2.5 w-2.5 rounded-sm" style={{ background: SERIES[i] }} />
              <span className="font-medium">{r ? runName(r) : id}</span>
              <span className="text-xs text-ink-3">{i === 0 ? "baseline" : r ? shortDate(r.started) : ""}</span>
              <button aria-label="Remove" className="rounded p-0.5 text-ink-3 hover:bg-surface-2 hover:text-ink" onClick={() => setIds(ids.filter((x) => x !== id))}><X size={13} /></button>
            </span>
          );
        })}
        {ids.length < MAX_COMPARE && candidates.length > 0 && (
          <Select label="Add run" value="" onChange={(v) => v && setIds([...ids, v])} className="w-60">
            <option value="">+ Add a run…</option>
            {candidates.map((r) => (
              <option key={r.id} value={r.id}>
                {runName(r)}, {r.tier}, {shortDate(r.started)}{r.intelligence_index !== null ? ` (${fmt(r.intelligence_index)})` : ""}
              </option>
            ))}
          </Select>
        )}
      </div>

      {ids.length < 2 ? (
        <Empty icon={<GitCompareArrows size={28} />} title="Pick at least two runs">
          Add runs above, or tick them on the <Link className="text-accent hover:underline" to="/">leaderboard</Link> or in the <Link className="text-accent hover:underline" to="/runs">run history</Link>.
        </Empty>
      ) : error ? (
        <ErrorBox error={error} />
      ) : !data ? (
        <Spinner label="Scoring" />
      ) : (
        <>
          {data.warnings.length > 0 && (
            <div className="mb-6">
              <Callout><b>Caution:</b> {data.warnings.slice(0, 4).join(" ")}{data.warnings.length > 4 ? ` (+${data.warnings.length - 4} more)` : ""}</Callout>
            </div>
          )}
          <div className="mb-5 grid gap-5 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
            <Card title="Capability profile" subtitle="All indexes, 0 to 100">
              <RadarCompare series={series} rows={data.indexes.map((row) => ({ label: shorten(row.label), ...Object.fromEntries(row.cells.map((c, i) => [`r${i}`, c.value])) }))} />
            </Card>
            <Card title="Indexes" subtitle="Difference vs baseline" pad={false}>
              <DiffTable runs={data.runs} rows={data.indexes} kind="index" />
            </Card>
          </div>
          <Card className="mb-5" title="Benchmark accuracy" subtitle="Per benchmark, %">
            <GroupedBars
              series={series}
              height={360}
              rows={data.benchmarks.filter((b) => b.cells.filter((c) => c.value !== null).length > 1).map((row) => ({ label: shorten(benchLabel(row.key)), ...Object.fromEntries(row.cells.map((c, i) => [`r${i}`, c.value === null ? null : +(c.value * 100).toFixed(1)])) }))}
            />
          </Card>
          <Card title="Benchmarks" subtitle="Accuracy, and the difference from the baseline in points" pad={false}>
            <DiffTable runs={data.runs} rows={data.benchmarks} kind="bench" />
          </Card>
        </>
      )}
    </>
  );
}

const dupName = (runs: RunSummary[], r: RunSummary) => runs.filter((x) => runName(x) === runName(r)).length > 1;

function shorten(s: string) {
  return s.replace("Intelligence Index (AA-style)", "Intelligence").replace("Finance & Accounting", "Finance").replace("Healthcare & Medical", "Healthcare").replace("MMLU-Pro ", "MMLU-Pro ");
}

function Diff({ c, kind }: { c: CompareCell; kind: "index" | "bench" }) {
  if (c.diff === null || c.diff === undefined) return null;
  const v = kind === "bench" ? c.diff * 100 : c.diff;
  const sig = c.significant;
  const Icon = Math.abs(v) < 0.05 ? Minus : v > 0 ? ArrowUp : ArrowDown;
  return (
    <span
      title={sig === null ? "significance unknown (no standard error)" : sig ? "significant" : "within noise"}
      className={clsx(
        "ml-2 inline-flex items-center gap-0.5 rounded px-1 text-[11px] font-medium",
        sig ? (v > 0 ? "bg-good-soft text-good" : "bg-bad-soft text-bad") : "text-ink-3",
      )}
    >
      <Icon size={10} strokeWidth={2.5} />
      {Math.abs(v).toFixed(1)}
      {sig && <span className="sr-only"> significant</span>}
    </span>
  );
}

function DiffTable({ runs, rows, kind }: { runs: RunSummary[]; rows: TCompare["indexes"]; kind: "index" | "bench" }) {
  return (
    <div className="overflow-x-auto scroll-thin">
      <table className="w-full text-[13px]">
        <thead className="border-y border-line text-[13px] text-ink-2">
          <tr>
            <th className="px-4 py-2.5 text-left font-medium">{kind === "index" ? "Index" : "Benchmark"}</th>
            {runs.map((r, i) => (
              <th key={r.id} className="px-3 py-2.5 text-right font-medium">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-2 w-2 rounded-sm" style={{ background: SERIES[i] }} />
                  <span className="max-w-[130px] truncate">{runName(r)}</span>
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.key} className="border-b border-line last:border-0">
              <td className="px-4 py-2.5">
                <div className="text-ink">{kind === "bench" ? benchLabel(row.key) : row.label}</div>
                {kind === "bench" && <div className="font-mono text-[11px] text-ink-3">{row.key}</div>}
              </td>
              {row.cells.map((c, i) => (
                <td key={i} className="fig whitespace-nowrap px-3 py-2.5 text-right">
                  {c.value === null ? (
                    <span className="text-ink-3">-</span>
                  ) : (
                    <>
                      <span className={clsx(i === 0 ? "font-semibold" : "text-ink")}>{kind === "bench" ? `${(c.value * 100).toFixed(1)}%` : fmt(c.value)}</span>
                      {i > 0 && <Diff c={c} kind={kind} />}
                    </>
                  )}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex flex-wrap items-center gap-4 border-t border-line px-4 py-2.5 text-[11px] text-ink-3">
        <span className="inline-flex items-center gap-1"><span className="inline-flex items-center rounded bg-good-soft px-1 text-good"><Plus size={9} />x</span> significantly better than baseline</span>
        <span className="inline-flex items-center gap-1"><span className="inline-flex items-center rounded bg-bad-soft px-1 text-bad"><Minus size={9} />x</span> significantly worse</span>
        <span>grey: within noise</span>
      </div>
    </div>
  );
}
