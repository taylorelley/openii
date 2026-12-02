import clsx from "clsx";
import { useState, type ReactNode } from "react";
import {
  Bar, BarChart, CartesianGrid, Cell, ErrorBar, LabelList, Legend, Line, LineChart, PolarAngleAxis, PolarGrid,
  PolarRadiusAxis, Radar, RadarChart, ReferenceArea, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis,
} from "recharts";
import { SERIES, fmt } from "../lib/format";

/* ---------------------------------------------------------------- tooltip */

export function TipBox({ title, rows, foot }: { title?: ReactNode; rows: { key?: string; color?: string; label: ReactNode; value: ReactNode }[]; foot?: ReactNode }) {
  return (
    <div className="min-w-[160px] rounded-lg border border-line bg-surface px-3 py-2 text-xs shadow-float">
      {title && <div className="mb-1.5 font-semibold text-ink">{title}</div>}
      <div className="space-y-1">
        {rows.map((r, i) => (
          <div key={r.key ?? i} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-ink-2">
              {r.color && <span className="inline-block h-0.5 w-3 rounded" style={{ background: r.color }} />}
              {r.label}
            </span>
            <span className="tnum font-semibold text-ink">{r.value}</span>
          </div>
        ))}
      </div>
      {foot && <div className="mt-1.5 border-t border-line pt-1.5 text-ink-3">{foot}</div>}
    </div>
  );
}

/* ------------------------------------------------- ranked (leaderboard) bars */

export interface RankedDatum {
  id: string;
  name: string;
  sub?: string;
  value: number;
  ci?: [number, number] | null;
}

function WrappedTick({ x, y, payload, data }: { x?: number; y?: number; payload?: { value: string }; data: RankedDatum[] }) {
  const d = data.find((r) => r.id === payload?.value);
  if (!d) return null;
  const name = d.name.length > 18 ? d.name.slice(0, 17) + "…" : d.name;
  return (
    <g transform={`translate(${x},${y})`}>
      <text textAnchor="end" transform="rotate(-35)" dy={12} dx={-2} fontSize={11.5} fill="var(--ink-2)">
        {name}
      </text>
      {d.sub && (
        <text textAnchor="end" transform="rotate(-35)" dy={25} dx={-2} fontSize={10.5} fill="var(--ink-3)">
          {d.sub}
        </text>
      )}
    </g>
  );
}

export function RankedBars({ data, highlight, onSelect, height = 380, unit = "" }: {
  data: RankedDatum[]; highlight?: Set<string>; onSelect?: (id: string) => void; height?: number; unit?: string;
}) {
  // Emphasis, not decoration: the leader carries the accent, runs picked for
  // comparison a lighter accent, everything else stays neutral.
  const rows = data.map((d) => ({ ...d, err: d.ci ? [Math.max(0, d.value - d.ci[0]), Math.max(0, d.ci[1] - d.value)] : [0, 0] }));
  const fill = (r: RankedDatum, i: number) => (i === 0 ? "var(--accent)" : highlight?.has(r.id) ? "color-mix(in srgb, var(--accent) 45%, var(--bar))" : "var(--bar)");
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} margin={{ top: 28, right: 4, left: -18, bottom: 0 }} barCategoryGap="26%">
        <CartesianGrid vertical={false} />
        <XAxis dataKey="id" interval={0} height={88} tickLine={false} axisLine={{ stroke: "var(--axis)" }} tick={<WrappedTick data={data} />} />
        <YAxis tickLine={false} axisLine={false} width={44} domain={[0, (max: number) => Math.min(100, Math.ceil((max + 5) / 10) * 10)]} tick={{ fontSize: 11 }} />
        <Tooltip
          cursor={{ fill: "var(--surface-2)" }}
          content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const d = payload[0].payload as RankedDatum;
            return (
              <TipBox
                title={d.name}
                rows={[
                  { label: "Score", value: `${fmt(d.value)}${unit}` },
                  ...(d.ci ? [{ label: "95% CI", value: `${fmt(d.ci[0])} to ${fmt(d.ci[1])}` }] : []),
                ]}
                foot={d.sub}
              />
            );
          }}
        />
        <Bar dataKey="value" radius={[4, 4, 0, 0]} maxBarSize={48} onClick={(d) => onSelect?.((d as unknown as RankedDatum).id)} cursor={onSelect ? "pointer" : undefined} isAnimationActive={false}>
          {rows.map((r, i) => (
            <Cell key={r.id} fill={fill(r, i)} />
          ))}
          <ErrorBar dataKey="err" width={4} strokeWidth={1.25} stroke="var(--ink-3)" direction="y" />
          <LabelList
            dataKey="value"
            content={(p) => {
              // sit above the CI whisker, not on it
              const { x = 0, y = 0, width = 0, height = 0, index = 0 } = p as { x?: number; y?: number; width?: number; height?: number; index?: number };
              const r = rows[index];
              const up = r && r.value > 0 ? (r.err[1] * Number(height)) / r.value : 0;
              return (
                <text x={Number(x) + Number(width) / 2} y={Number(y) - up - 7} textAnchor="middle" fontSize={12} fontWeight={index === 0 ? 650 : 500} fill={index === 0 ? "var(--ink)" : "var(--ink-2)"}>
                  {fmt(r?.value, 1)}
                </text>
              );
            }}
          />
        </Bar>
      </BarChart>
    </ResponsiveContainer>
  );
}

/* ------------------------------------------- compact horizontal ranked list */

export function HBarList({ rows, max = 100, onSelect, limit }: {
  rows: { id: string; name: string; value: number | null; ci?: [number, number] | null; sub?: string }[]; max?: number; onSelect?: (id: string) => void; limit?: number;
}) {
  const shown = (limit ? rows.slice(0, limit) : rows).filter((r) => r.value !== null);
  return (
    <ol className="space-y-1.5">
      {shown.map((r, i) => (
        <li key={r.id}>
          <button onClick={() => onSelect?.(r.id)} className="group grid w-full grid-cols-[1.25rem_minmax(0,9.5rem)_1fr_2.75rem] items-center gap-2 rounded-md px-1 py-0.5 text-left hover:bg-surface-2" title={r.ci ? `95% CI ${fmt(r.ci[0])} to ${fmt(r.ci[1])}` : undefined}>
            <span className="tnum text-[11px] text-ink-3">{i + 1}</span>
            <span className="truncate text-[13px] text-ink">{r.name}</span>
            <span className="relative h-1.5 rounded-full">
              <span className="absolute inset-y-0 left-0 rounded-full" style={{ width: `${Math.max(1, ((r.value ?? 0) / max) * 100)}%`, background: i === 0 ? "var(--accent)" : "var(--bar)" }} />
              {r.ci && (
                <span className="absolute top-1/2 h-px -translate-y-1/2 bg-ink-2 opacity-60" style={{ left: `${(r.ci[0] / max) * 100}%`, width: `${Math.max(0.5, ((r.ci[1] - r.ci[0]) / max) * 100)}%` }} />
              )}
            </span>
            <span className="tnum text-right text-[13px] font-semibold text-ink">{fmt(r.value)}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

/* --------------------------------------------------------------- scatter */

export interface ScatterPoint { id: string; name: string; x: number; y: number; group: string; sub?: string; label?: string }

/** 1-2-5 ticks across a log domain. */
function logTicks(lo: number, hi: number): number[] {
  const out: number[] = [];
  for (let e = Math.floor(Math.log10(lo)); e <= Math.ceil(Math.log10(hi)); e++)
    for (const m of [1, 2, 5]) {
      const v = m * 10 ** e;
      if (v >= lo && v <= hi) out.push(v);
    }
  return out;
}

/** Direct-label only points that have room: the highest-scoring first, and
 * skip any label that would collide with one already placed. */
function placeLabels(points: ScatterPoint[], dom: [number, number], yMax: number, logX: boolean): ScatterPoint[] {
  const nx = (x: number) => (logX ? (Math.log(x) - Math.log(dom[0])) / (Math.log(dom[1]) - Math.log(dom[0])) : (x - dom[0]) / (dom[1] - dom[0]));
  const placed: { x: number; y: number; w: number }[] = [];
  const order = [...points].sort((a, b) => b.y - a.y);
  const show = new Set<string>();
  const pts = points.map((p) => ({ id: p.id, x: nx(p.x), y: p.y / yMax }));
  for (const p of order) {
    const x = nx(p.x), y = p.y / yMax, w = 0.008 * p.name.length + 0.02;
    if (placed.some((q) => Math.abs(q.y - y) < 0.05 && x < q.x + q.w && q.x < x + w)) continue;
    // a label runs right of its point: skip it if another point sits under it
    if (pts.some((q) => q.id !== p.id && Math.abs(q.y - y) < 0.035 && q.x > x && q.x < x + w)) continue;
    placed.push({ x, y, w });
    show.add(p.id);
  }
  return points.map((p) => ({ ...p, label: show.has(p.id) ? p.name : "" }));
}

const SHAPES = ["circle", "diamond", "square"] as const;

export function ScatterPlot({ points, groups, xLabel, yLabel, xFormat, yFormat = (v) => fmt(v), onSelect, logX, quadrant, height = 420 }: {
  points: ScatterPoint[]; groups: string[]; xLabel: string; yLabel: string; xFormat: (v: number) => string; yFormat?: (v: number) => string;
  onSelect?: (id: string) => void; logX?: boolean; quadrant?: "low-x" | "high-x"; height?: number;
}) {
  const xs = points.map((p) => p.x).filter((v) => v > 0 || !logX);
  const ys = points.map((p) => p.y);
  const xMin = xs.length ? Math.min(...xs) : 0, xMax = xs.length ? Math.max(...xs) : 1;
  const yMax = ys.length ? Math.max(...ys) : 100;
  const xMid = logX ? Math.sqrt(xMin * xMax) : (xMin + xMax) / 2;
  const yMid = ys.length ? (Math.min(...ys) + yMax) / 2 : 50;
  const domainX: [number, number] = logX ? [xMin / 1.5, xMax * 1.5] : [Math.max(0, xMin - (xMax - xMin) * 0.1), xMax + (xMax - xMin) * 0.1 || 1];
  const yTop = Math.min(100, Math.ceil((yMax + 5) / 10) * 10);
  const labelled = placeLabels(points, domainX, yTop, !!logX);
  const ticks = logX ? logTicks(domainX[0], domainX[1]) : undefined;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ScatterChart margin={{ top: 16, right: 24, bottom: 28, left: 4 }}>
        <CartesianGrid />
        {quadrant && points.length > 1 && (
          <ReferenceArea
            x1={quadrant === "low-x" ? domainX[0] : xMid}
            x2={quadrant === "low-x" ? xMid : domainX[1]}
            y1={yMid}
            y2={Math.min(100, Math.ceil((yMax + 5) / 10) * 10)}
            fill="var(--good)"
            fillOpacity={0.06}
            stroke="none"
            ifOverflow="hidden"
            label={{ value: "Most attractive quadrant", position: "insideTopLeft", fill: "var(--good)", fontSize: 11 }}
          />
        )}
        <XAxis type="number" dataKey="x" name={xLabel} scale={logX ? "log" : "linear"} domain={domainX} ticks={ticks} tickFormatter={xFormat} tick={{ fontSize: 11 }} allowDataOverflow
          label={{ value: xLabel, position: "insideBottom", offset: -16, fill: "var(--ink-2)", fontSize: 12 }} />
        <YAxis type="number" dataKey="y" name={yLabel} domain={[0, (m: number) => Math.min(100, Math.ceil((m + 5) / 10) * 10)]} tickFormatter={(v) => fmt(v, 0)} tick={{ fontSize: 11 }}
          label={{ value: yLabel, angle: -90, position: "insideLeft", offset: 14, fill: "var(--ink-2)", fontSize: 12, style: { textAnchor: "middle" } }} />
        <ZAxis range={[90, 90]} />
        <Tooltip
          cursor={{ strokeDasharray: "0", stroke: "var(--axis)" }}
          content={({ active, payload }) => {
            if (!active || !payload?.length) return null;
            const p = payload[0].payload as ScatterPoint;
            return <TipBox title={p.name} rows={[{ label: yLabel, value: yFormat(p.y) }, { label: xLabel, value: xFormat(p.x) }]} foot={p.sub} />;
          }}
        />
        {groups.length > 1 && <Legend itemSorter={null} verticalAlign="top" align="right" height={28} iconSize={10} wrapperStyle={{ fontSize: 12, color: "var(--ink-2)" }} />}
        {groups.map((g, i) => (
          <Scatter key={g} name={g} data={labelled.filter((p) => p.group === g)} fill={SERIES[i]} shape={SHAPES[i % SHAPES.length]}
            onClick={(d) => onSelect?.((d as unknown as ScatterPoint).id)} cursor={onSelect ? "pointer" : undefined} stroke="var(--surface)" strokeWidth={2} isAnimationActive={false}>
            <LabelList dataKey="label" position="right" offset={8} style={{ fill: "var(--ink-2)", fontSize: 11 }} />
          </Scatter>
        ))}
      </ScatterChart>
    </ResponsiveContainer>
  );
}

/* ----------------------------------------------------------- trend lines */

export function TrendChart({ rows, series, height = 340, onSelect }: {
  rows: Record<string, number | string | null>[]; series: { key: string; name: string; color: string }[]; height?: number; onSelect?: (runId: string) => void;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <LineChart data={rows} margin={{ top: 8, right: 16, bottom: 8, left: -12 }}
        onClick={(e) => { const p = (e as unknown as { activePayload?: { payload: Record<string, string> }[] })?.activePayload?.[0]?.payload; if (p?.__id) onSelect?.(p.__id); }}>
        <CartesianGrid vertical={false} />
        <XAxis dataKey="t" type="number" scale="time" domain={["dataMin", "dataMax"]} tickFormatter={(t) => new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short" })} tick={{ fontSize: 11 }} />
        <YAxis domain={[0, (m: number) => Math.min(100, Math.ceil((m + 5) / 10) * 10)]} tick={{ fontSize: 11 }} tickLine={false} axisLine={false} />
        <Tooltip
          content={({ active, payload, label }) => {
            if (!active || !payload?.length) return null;
            return (
              <TipBox
                title={new Date(label as number).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })}
                rows={payload.filter((p) => p.value !== null && p.value !== undefined).map((p) => ({ key: String(p.dataKey), color: p.color, label: p.name, value: fmt(p.value as number) }))}
              />
            );
          }}
        />
        {series.map((s) => (
          <Line key={s.key} type="monotone" dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={2} dot={{ r: 4, strokeWidth: 2, stroke: "var(--surface)", fill: s.color }} activeDot={{ r: 6 }} connectNulls isAnimationActive={false} />
        ))}
      </LineChart>
    </ResponsiveContainer>
  );
}

/* --------------------------------------------------------------- compare */

export function GroupedBars({ rows, series, height = 320 }: {
  rows: Record<string, number | string | null>[]; series: { key: string; name: string; color: string }[]; height?: number;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 8, left: -12 }} barGap={2} barCategoryGap="20%">
        <CartesianGrid vertical={false} />
        <XAxis dataKey="label" interval={0} tickLine={false} height={96}
          tick={({ x, y, payload }) => (
            <text x={x} y={y} dy={10} textAnchor="end" transform={`rotate(-35 ${x} ${y})`} fontSize={11} fill="var(--ink-2)">{payload.value}</text>
          )} />
        <YAxis domain={[0, 100]} tick={{ fontSize: 11 }} tickLine={false} axisLine={false} />
        <Tooltip
          cursor={{ fill: "var(--surface-2)" }}
          content={({ active, payload, label }) => {
            if (!active || !payload?.length) return null;
            return <TipBox title={label as string} rows={payload.map((p) => ({ key: String(p.dataKey), color: p.color as string, label: p.name, value: fmt(p.value as number) }))} />;
          }}
        />
        <Legend itemSorter={null} verticalAlign="top" align="left" height={30} iconType="square" iconSize={10} wrapperStyle={{ fontSize: 12 }} />
        {series.map((s) => (
          <Bar key={s.key} dataKey={s.key} name={s.name} fill={s.color} radius={[4, 4, 0, 0]} maxBarSize={28} isAnimationActive={false} />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}

export function RadarCompare({ rows, series, height = 340 }: {
  rows: Record<string, number | string | null>[]; series: { key: string; name: string; color: string }[]; height?: number;
}) {
  return (
    <ResponsiveContainer width="100%" height={height}>
      <RadarChart data={rows} outerRadius="78%" margin={{ top: 8, right: 24, bottom: 8, left: 24 }}>
        <PolarGrid />
        <PolarAngleAxis dataKey="label" tick={{ fontSize: 11, fill: "var(--ink-2)" }} />
        <PolarRadiusAxis domain={[0, 100]} tick={false} axisLine={false} />
        <Tooltip content={({ active, payload, label }) => {
          if (!active || !payload?.length) return null;
          return <TipBox title={label as string} rows={payload.map((p) => ({ key: String(p.dataKey), color: p.color as string, label: p.name, value: fmt(p.value as number) }))} />;
        }} />
        <Legend itemSorter={null} verticalAlign="bottom" iconType="plainline" wrapperStyle={{ fontSize: 12 }} />
        {series.map((s) => (
          <Radar key={s.key} dataKey={s.key} name={s.name} stroke={s.color} strokeWidth={2} fill={s.color} fillOpacity={0.08} isAnimationActive={false} />
        ))}
      </RadarChart>
    </ResponsiveContainer>
  );
}

/* ----------------------------------------------------- accuracy bar (inline) */

export function AccBar({ value, ci, floor }: { value: number; ci?: [number, number] | null; floor?: number | null }) {
  const [hover, setHover] = useState(false);
  return (
    <div className="relative h-2 w-full min-w-[80px] rounded-full bg-surface-2" onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      {floor !== undefined && floor !== null && floor > 0 && (
        <span className="absolute inset-y-0 left-0 rounded-l-full bg-surface-3" style={{ width: `${floor * 100}%` }} title={`chance / floor ${Math.round(floor * 100)}%`} />
      )}
      <span className={clsx("absolute inset-y-0 left-0 rounded-full bg-[var(--s1)]", hover && "brightness-110")} style={{ width: `${Math.max(0.5, value * 100)}%` }} />
      {ci && <span className="absolute top-1/2 h-[3px] -translate-y-1/2 rounded bg-ink opacity-50" style={{ left: `${ci[0] * 100}%`, width: `${Math.max(0.4, (ci[1] - ci[0]) * 100)}%` }} />}
    </div>
  );
}
